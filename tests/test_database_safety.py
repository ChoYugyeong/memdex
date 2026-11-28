"""Real connections, races and process rollback; no live user DB or model calls."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch

from memdex import database, doctor
from memdex.board import read_db
from memdex.cli import main
from memdex.project import resolve
from memdex.store import Store, SCHEMA_VERSION
from memdex import store as store_module


class PausingConnection:
    """Hold a real already-read decision while a competing connection tries to write."""
    def __init__(self, db, prefix, read, release):
        self.db, self.prefix, self.read, self.release = db, prefix, read, release
        self.paused = False

    def __getattr__(self, name):
        return getattr(self.db, name)

    def __enter__(self):
        self.db.__enter__()
        return self

    def __exit__(self, *args):
        return self.db.__exit__(*args)

    def execute(self, sql, *args):
        cursor = self.db.execute(sql, *args)
        if sql.startswith(self.prefix) and not self.paused:
            self.paused = True
            row = cursor.fetchone()
            cursor.close()
            self.read.set()
            if not self.release.wait(5):
                raise TimeoutError("test failed to release the competing writer")
            class Row:
                def fetchone(self):
                    return row
            return Row()
        return cursor


class DatabaseSafetyTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.project = resolve(self.root)
        self.path = self.root / 'memory.db'
        self.store = Store(str(self.path))
        self.addCleanup(self.store.close)

    def task(self):
        return self.store.create_task(self.project, 'owner', 'Check concurrency', 'One valid transition')

    def race(self, operation, prefix):
        ready = threading.Barrier(3)
        read, release, second_done = threading.Event(), threading.Event(), threading.Event()
        def run(first):
            with closing(Store(str(self.path))) as store:
                if first:
                    store.db = PausingConnection(store.db, prefix, read, release)
                ready.wait(5)
                if not first:
                    if not read.wait(5):
                        raise TimeoutError('first writer never read')
                try:
                    return ('ok', operation(store))
                except ValueError as exc:
                    return ('refused', str(exc))
                finally:
                    if not first:
                        second_done.set()
        with ThreadPoolExecutor(2) as pool:
            a, b = pool.submit(run, True), pool.submit(run, False)
            ready.wait(5)
            try:
                self.assertTrue(read.wait(5))
                # The legacy code completes B against A's stale read; the fix waits for A's commit.
                second_done.wait(.25)
            finally:
                release.set()
            return [a.result(10), b.result(10)]

    def test_same_task_cannot_start_twice_from_stale_state(self):
        task = self.task()
        result = self.race(lambda s: s.task_action(self.project, 'owner', task, 'start'), 'SELECT * FROM tasks')
        self.assertEqual([r[0] for r in result], ['ok', 'refused'], result)
        events = self.store.task_events(self.project, task)
        self.assertEqual([r['action'] for r in events].count('start'), 1)

    def test_task_limit_check_and_insert_are_atomic(self):
        def create(s):
            s.TASK_MAX_PER_PROJECT = 1
            return s.create_task(self.project, 'owner', 'One slot', 'Only one task fits')
        result = self.race(create, 'SELECT count(*) FROM tasks')
        self.assertEqual([r[0] for r in result], ['ok', 'refused'], result)
        self.assertEqual(self.store.task_count(self.project), 1)

    def test_failed_event_insert_rolls_back_the_state_change(self):
        task = self.task()
        self.store.db.execute("CREATE TRIGGER reject_event BEFORE INSERT ON task_events "
                              "BEGIN SELECT RAISE(ABORT,'event failed'); END")
        with self.assertRaisesRegex(sqlite3.IntegrityError, 'event failed'):
            self.store.task_action(self.project, 'owner', task, 'start')
        self.assertEqual(self.store.task_rows(self.project)[0]['status'], 'todo')
        self.assertFalse(self.store.db.in_transaction)

    def test_nested_task_operation_does_not_commit_its_caller(self):
        self.store.db.execute('BEGIN IMMEDIATE')
        self.task()
        self.assertTrue(self.store.db.in_transaction)
        self.store.db.rollback()
        self.assertEqual(self.store.task_count(self.project), 0)

    def test_nested_failure_does_not_undo_prior_outer_work(self):
        db = self.store.db
        db.execute('BEGIN IMMEDIATE')
        task = self.task()
        with self.assertRaises(ValueError):
            with database.write_transaction(db):
                db.execute("UPDATE tasks SET title='bad' WHERE id=?", (task,))
                raise ValueError('roll back just this nested scope')
        self.assertEqual(self.store.task_rows(self.project)[0]['title'], 'Check concurrency')
        db.commit()

    def test_busy_timeout_leaves_no_partial_transition(self):
        task = self.task()
        with closing(Store(str(self.path))) as other:
            other.db.execute('BEGIN IMMEDIATE')
            self.store.db.execute('PRAGMA busy_timeout=50')
            started = time.monotonic()
            with self.assertRaises(sqlite3.OperationalError):
                self.store.task_action(self.project, 'owner', task, 'start')
            self.assertLess(time.monotonic() - started, 1)
            self.assertFalse(self.store.db.in_transaction)
            other.db.rollback()
        self.assertEqual(self.store.task_rows(self.project)[0]['status'], 'todo')
        self.assertEqual(len(self.store.task_events(self.project, task)), 1)

    def test_startup_retry_does_not_multiply_full_busy_timeouts(self):
        clock = [0]
        calls = []
        def locked():
            calls.append(1)
            clock[0] += 10
            raise sqlite3.OperationalError('database is locked')
        with patch.object(store_module.time, 'monotonic', side_effect=lambda: clock[0]):
            with self.assertRaises(sqlite3.OperationalError):
                store_module._retry(locked)
        self.assertEqual(len(calls), 1)

    def test_failed_initialization_closes_its_connection(self):
        failed = self.root / 'failed-start.db'
        with patch.object(Store, '_initialize', side_effect=RuntimeError('migration failed')):
            with self.assertRaisesRegex(RuntimeError, 'migration failed'):
                Store(str(failed))
        # Windows cannot rename an open sqlite file. The failed open must release it.
        failed.rename(self.root / 'released.db')

    def test_connections_cannot_leak_transactions_across_threads(self):
        with ThreadPoolExecutor(1) as pool:
            with self.assertRaises(sqlite3.ProgrammingError):
                pool.submit(self.store.db.execute, 'SELECT 1').result()

    def test_note_and_summary_model_waits_do_not_block_another_writer(self):
        task = self.task()
        (self.root / 'example.py').write_text('x = 1\n', encoding='utf-8')
        self.store.index(self.project)
        with closing(Store(str(self.path))) as other:
            other.db.execute('PRAGMA busy_timeout=50')
            def model(text):
                self.assertFalse(self.store.db.in_transaction)
                with other.db:
                    other.db.execute("UPDATE tasks SET title='writer can proceed' WHERE id=?", (task,))
                return b'fixture-vector'
            with patch.object(store_module.embed, 'model_name', return_value='fixture'), \
                    patch.object(store_module.embed, 'embed', side_effect=model) as embed_call:
                self.store.add_note(self.project, 'note', 'title', 'body', 'qa')
                self.store.save_summary(self.project, 'example.py', 'summary', 'qa')
            self.assertEqual(embed_call.call_count, 2)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM vectors').fetchone()[0], 2)

    def test_nested_note_skips_optional_model_and_preserves_outer_rollback(self):
        self.store.db.execute('BEGIN IMMEDIATE')
        with patch.object(store_module.embed, 'model_name', return_value='fixture'), \
                patch.object(store_module.embed, 'embed') as model:
            self.store.add_note(self.project, 'note', 'nested', 'body', 'qa')
            model.assert_not_called()
        self.assertTrue(self.store.db.in_transaction)
        self.store.db.rollback()
        self.assertEqual(self.store.count_notes(self.project), 0)

    def test_read_snapshot_stays_consistent_and_does_not_block_writer(self):
        task = self.task()
        with read_db(self.path) as reader:
            self.assertEqual(reader.execute('SELECT status FROM tasks WHERE id=?', (task,)).fetchone()[0], 'todo')
            self.store.task_action(self.project, 'owner', task, 'start')
            self.assertEqual(reader.execute('SELECT status FROM tasks WHERE id=?', (task,)).fetchone()[0], 'todo')
            self.assertEqual(reader.execute('SELECT count(*) FROM task_events WHERE task_id=?', (task,)).fetchone()[0], 1)
            with self.assertRaises(sqlite3.OperationalError):
                reader.execute("UPDATE tasks SET title='forbidden'")
            with self.assertRaises(sqlite3.OperationalError):
                reader.execute('CREATE TEMP TABLE hidden_write(x)')
        with read_db(self.path) as reader:
            self.assertEqual(reader.execute('SELECT status FROM tasks WHERE id=?', (task,)).fetchone()[0], 'in_progress')

    def test_process_death_rolls_back_uncommitted_state_and_event(self):
        task = self.task()
        code = ("import sqlite3,os,sys; db=sqlite3.connect(sys.argv[1]); db.execute('BEGIN IMMEDIATE'); "
                "db.execute(\"UPDATE tasks SET status='in_progress'\"); "
                "db.execute(\"INSERT INTO task_events(project,task_id,actor,action,detail,created_at) "
                "VALUES('p',1,'worker','start','uncommitted',0)\"); os._exit(0)")
        result = subprocess.run([sys.executable, '-c', code, str(self.path)], capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.store.task_rows(self.project)[0]['status'], 'todo')
        self.assertEqual(len(self.store.task_events(self.project, task)), 1)
        self.assertEqual(self.store.db.execute('PRAGMA quick_check').fetchone()[0], 'ok')

    def test_future_schema_is_refused_before_any_changes(self):
        future = self.root / 'future.db'
        with closing(sqlite3.connect(future)) as db:
            db.execute(f'PRAGMA user_version={SCHEMA_VERSION + 1}')
        before = future.read_bytes()
        with self.assertRaisesRegex(RuntimeError, 'newer'):
            Store(str(future))
        self.assertEqual(future.read_bytes(), before)
        self.assertFalse(Path(str(future) + '-wal').exists())

    def test_backup_is_standalone_verified_and_keeps_committed_wal(self):
        task = self.task()
        self.assertTrue(Path(str(self.path) + '-wal').exists())
        self.store.db.execute('BEGIN IMMEDIATE')
        self.store.db.execute("UPDATE tasks SET title='uncommitted' WHERE id=?", (task,))
        try:
            result = database.backup_database(self.path, self.root / '한글 backups')
        finally:
            self.store.db.rollback()
        target = Path(result['path'])
        self.assertEqual(result['sha256'], hashlib.sha256(target.read_bytes()).hexdigest())
        self.assertEqual(json.loads(target.with_suffix('.json').read_text(encoding='utf-8'))['integrity'], 'ok')
        with read_db(target) as reader:
            self.assertEqual(reader.execute('SELECT title FROM tasks WHERE id=?', (task,)).fetchone()[0], 'Check concurrency')
            self.assertEqual(reader.execute('PRAGMA journal_mode').fetchone()[0], 'delete')
            self.assertEqual(reader.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
        self.assertFalse(Path(str(target) + '-wal').exists())

    def test_backup_does_not_initialize_or_migrate_source_and_names_are_unique(self):
        future = self.root / 'future.db'
        with closing(sqlite3.connect(future)) as db:
            db.execute(f'PRAGMA user_version={SCHEMA_VERSION + 1}')
        before = future.read_bytes()
        first = database.backup_database(future, self.root / 'backups')
        second = database.backup_database(future, self.root / 'backups')
        self.assertNotEqual(first['path'], second['path'])
        self.assertEqual(future.read_bytes(), before)
        self.assertEqual(first['schema'], SCHEMA_VERSION + 1)

    def test_missing_or_failed_backup_is_never_published(self):
        missing = self.root / 'missing.db'
        with self.assertRaises(ValueError):
            database.backup_database(missing)
        self.assertFalse(missing.exists())
        with self.assertRaises(TimeoutError):
            database.backup_database(self.path, self.root / 'failed', timeout=-1)
        self.assertEqual(list((self.root / 'failed').glob('*.db')), [])
        self.assertEqual(len(list((self.root / 'failed').glob('*.partial'))), 1)

    def test_backup_cli_advises_actual_read_only_command(self):
        self.task()
        output = io.StringIO()
        with redirect_stdout(output):
            code = main(['backup', '--db', str(self.path), '--to', str(self.root / 'backups')])
        self.assertEqual(code, 0, output.getvalue())
        self.assertIn('memdex board --db', output.getvalue())
        self.assertIn('Other commands with --db may write', output.getvalue())

    def test_durability_and_runtime_diagnostics_are_truthful(self):
        self.assertEqual(self.store.db.execute('PRAGMA synchronous').fetchone()[0], 2)
        for version in ((3, 49, 1), (3, 50, 6), (3, 51, 2), (3, 45, 0)):
            self.assertFalse(database.wal_reset_fixed(version))
        for version in ((3, 44, 6), (3, 50, 7), (3, 51, 3), (3, 53, 3)):
            self.assertTrue(database.wal_reset_fixed(version))
        with patch.object(doctor, 'wal_reset_fixed', return_value=False):
            report = doctor.run(path=str(self.root), db_path=str(self.path), offline=True)
        checks = {check.label: check for check in report.checks}
        self.assertEqual(checks['sqlite'].status, 'warn')
        self.assertIn('missing WAL-reset fix', checks['sqlite'].detail)
        self.assertEqual(checks['backup'].status, 'warn')
        database.backup_database(self.path)
        report = doctor.run(path=str(self.root), db_path=str(self.path), offline=True)
        self.assertEqual(next(c for c in report.checks if c.label == 'backup').status, 'ok')


if __name__ == '__main__':
    unittest.main()
