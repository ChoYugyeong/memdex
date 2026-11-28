"""Local worker ownership, interrupted retries and polling without write side effects."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import threading
import time
import unittest
from unittest.mock import patch

from memdex import collector, organizer as org
from memdex.store import Store
from tests import test_collector as collection_fixture, test_organizer as organization_fixture


class CollectionRecoveryTests(unittest.TestCase):
    setUp = collection_fixture.CollectorTests.setUp
    transcript = collection_fixture.CollectorTests.transcript
    run_collect = collection_fixture.CollectorTests.run_collect

    def test_legacy_unclaimed_reservation_can_complete(self):
        self.transcript([collection_fixture.turn('Upgrade a queued run')])
        rid = collector.reserve(self.db, self.project)
        with closing(Store(self.db)) as store, store.db:
            store.db.execute('DROP TABLE memory_collect_jobs')
        state = collector.run(self.db, self.project, rid, self.chats)
        self.assertEqual(state['run']['state'], 'completed')
        self.assertEqual(state['total'], 1)

    def test_legacy_note_without_receipt_is_reused_after_upgrade(self):
        _, key = self.transcript([collection_fixture.turn('Recover the old note')])
        self.chats.refresh(force=True)
        chat = self.chats.chats[self.project.key][key]
        turns, _, _ = collector.read_chunk(chat, {'offset': 0, 'part': 0})
        digest = hashlib.sha256(json.dumps(turns, ensure_ascii=False).encode()).hexdigest()
        marker = hashlib.sha256((key + digest).encode()).hexdigest()[:16]
        with closing(Store(self.db)) as store:
            nid = store.add_note(self.project, 'note', '[auto] Legacy title · ' + marker,
                                 'Previously saved summary', 'local-collector')
        state = self.run_collect()
        self.assertEqual(state['total'], 1)
        self.assertEqual(state['notes'][0]['id'], nid)
        self.assertEqual(state['notes'][0]['source'], key)
        self.assertEqual(state['run']['notes'], 0)

    def test_run_keeps_the_model_chosen_when_reserved(self):
        self.transcript([collection_fixture.turn('Remember the decision')])
        rid = collector.reserve(self.db, self.project)
        collector.configure(self.db, self.project, {'model': 'different:model'})
        collector.run(self.db, self.project, rid, self.chats)
        self.assertEqual(self.model.call_args.args[1], 'test:small')

    def test_optional_embedding_is_saved_without_holding_the_writer(self):
        self.transcript([collection_fixture.turn('Semantic memory remains searchable')])
        vector = b'\x00\x00\x80\x3f'
        def embed(text):
            # A separate writer must be able to commit during the slow model call.
            with closing(sqlite3.connect(self.db, timeout=.1)) as db, db:
                db.execute("UPDATE memory_collect_settings SET config=config")
            return vector
        with patch.object(Store, '_embed_model', return_value='fixture-embedding'), \
                patch('memdex.store.embed.embed', side_effect=embed) as model:
            state = self.run_collect()
        self.assertEqual(state['run']['state'], 'completed')
        model.assert_called_once()
        with closing(Store(self.db)) as store:
            saved = store.db.execute("SELECT vec FROM vectors WHERE src='note'").fetchone()
        self.assertEqual(saved[0], vector)

    def test_duplicate_workers_do_not_call_the_model_twice(self):
        self.transcript([collection_fixture.turn('Remember the decision')])
        rid = collector.reserve(self.db, self.project)
        entered, release = threading.Event(), threading.Event()
        calls = []
        def model(*args, **kwargs):
            calls.append(1)
            if len(calls) == 1:
                entered.set()
                if not release.wait(5):
                    raise TimeoutError('test did not release model')
            return 'completed', '{"title":"One decision","summary":"Store exactly once"}'
        self.model.side_effect = model
        with ThreadPoolExecutor(2) as pool:
            first = pool.submit(collector.run, self.db, self.project, rid, self.chats)
            try:
                self.assertTrue(entered.wait(5))
                duplicate = pool.submit(collector.run, self.db, self.project, rid, self.chats)
                duplicate.result(5)
            finally:
                release.set()
            first.result(5)
        self.assertEqual(len(calls), 1)
        self.assertEqual(collector.status(self.db, self.project)['total'], 1)

    def test_receipt_failure_rolls_back_note_and_cursor_together(self):
        self.transcript([collection_fixture.turn('Persist with receipt')])
        with closing(Store(self.db)) as store:
            store.db.execute("CREATE TRIGGER reject_receipt BEFORE INSERT ON memory_collect_batches "
                             "BEGIN SELECT RAISE(ABORT,'receipt failed'); END")
        result = self.run_collect()
        self.assertEqual(result['run']['state'], 'failed')
        self.assertEqual(result['total'], 0)
        with closing(Store(self.db)) as store:
            self.assertEqual(store.db.execute('SELECT count(*) FROM memory_collect_sources').fetchone()[0], 0)
            store.db.execute('DROP TRIGGER reject_receipt')
        self.assertEqual(self.run_collect()['total'], 1)

    def test_expired_worker_cannot_advance_filtered_chunk_or_complete(self):
        self.transcript([collection_fixture.turn('not visible', 'assistant', 'analysis')])
        rid = collector.reserve(self.db, self.project)
        read_chunk = collector.read_chunk
        replacement = []
        def expire(*args):
            chunk = read_chunk(*args)
            with closing(Store(self.db)) as store, store.db:
                store.db.execute('UPDATE memory_collect_runs SET updated=0 WHERE id=?', (rid,))
            replacement.append(collector.reserve(self.db, self.project))
            return chunk
        with patch.object(collector, 'read_chunk', side_effect=expire):
            collector.run(self.db, self.project, rid, self.chats)
        self.assertIsNotNone(replacement[0])
        with closing(Store(self.db)) as store:
            self.assertEqual(store.db.execute('SELECT state FROM memory_collect_runs WHERE id=?', (rid,)).fetchone()[0], 'interrupted')
            self.assertEqual(store.db.execute('SELECT count(*) FROM memory_collect_sources').fetchone()[0], 0)
        self.model.assert_not_called()

    def test_launch_failure_does_not_leave_a_running_reservation(self):
        with patch.object(collector.threading, 'Thread') as thread:
            thread.return_value.start.side_effect = RuntimeError('cannot start thread')
            with self.assertRaises(Exception):
                collector.start(self.db, self.project)
        self.assertEqual(collector.status(self.db, self.project)['run']['state'], 'failed')
        self.assertIsNotNone(collector.reserve(self.db, self.project))

    def test_status_does_not_open_a_writer_or_create_missing_database(self):
        with patch.object(collector, 'Store', side_effect=AssertionError('status opened a writer')):
            state = collector.status(self.db, self.project)
        self.assertEqual(state['total'], 0)
        missing = self.root / 'never-created.db'
        state = collector.status(str(missing), self.project)
        self.assertEqual(state['settings'], collector.DEFAULTS)
        self.assertFalse(missing.exists())

    def test_readonly_status_handles_core_db_without_collection_tables(self):
        path = str(self.root / 'core-only.db')
        with closing(Store(path)) as store:
            store.add_note(self.project, 'note', 'already here', 'keep visible', 'qa')
        with patch.object(collector, 'Store', side_effect=AssertionError('status opened a writer')):
            state = collector.status(path, self.project)
        self.assertEqual(state['total'], 1)
        self.assertIsNone(state['run'])
        with closing(sqlite3.connect(path)) as db:
            self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='memory_collect_runs'").fetchone())


class OrganizationRecoveryTests(unittest.TestCase):
    setUp = organization_fixture.OrganizerTests.setUp
    make_project = organization_fixture.OrganizerTests.make_project
    row = organization_fixture.OrganizerTests.row
    notes = organization_fixture.OrganizerTests.notes
    plan = organization_fixture.OrganizerTests.plan
    select = organization_fixture.OrganizerTests.select

    def reserve_advice(self, plan):
        with patch.object(org.threading, 'Thread') as thread:
            result = org.advise(self.path, self.project, dict(plan=plan['id'], model='fixture'))
        return result, thread.call_args.kwargs['args'] if thread.called else None

    def expire(self, pid):
        with self.store.db:
            self.store.db.execute('UPDATE studio_organize_plans SET ai_started=? WHERE id=?', (time.time()-181, pid))

    def test_interrupted_advice_can_retry_same_preview(self):
        plan = self.plan()
        first, _ = self.reserve_advice(plan)
        self.assertTrue(first['started'])
        self.expire(plan['id'])
        self.assertEqual(org.read(self.path, self.project)['plan']['ai_state'], 'interrupted')
        retried, _ = self.reserve_advice(plan)
        self.assertTrue(retried['started'])

    def test_late_old_advice_cannot_overwrite_new_attempt(self):
        plan = self.plan()
        _, old_args = self.reserve_advice(plan)
        new_args = []
        candidate = plan['items'][0]['id']
        def result(reason):
            return 'completed', json.dumps({'suggestions': [{'id': candidate, 'priority': 'normal', 'reason': reason}]})
        def stale_model(*args, **kwargs):
            self.expire(plan['id'])
            started, args = self.reserve_advice(plan)
            self.assertTrue(started['started'])
            new_args.extend(args)
            return result('stale answer')
        with patch.object(org, 'run_ollama', side_effect=stale_model):
            org._ai_worker(*old_args)
        state = org.read(self.path, self.project)['plan']
        self.assertEqual(state['ai_state'], 'running')
        self.assertNotIn('stale answer', json.dumps(state))
        with patch.object(org, 'run_ollama', return_value=result('fresh answer')):
            org._ai_worker(*new_args)
        self.assertEqual(org.read(self.path, self.project)['plan']['ai']['suggestions'][0]['reason'], 'fresh answer')

    def test_thread_start_failure_becomes_retryable_failure(self):
        plan = self.plan()
        with patch.object(org.threading, 'Thread') as thread:
            thread.return_value.start.side_effect = RuntimeError('cannot start thread')
            with self.assertRaises(Exception):
                org.advise(self.path, self.project, dict(plan=plan['id'], model='fixture'))
        self.assertEqual(org.read(self.path, self.project)['plan']['ai_state'], 'failed')
        self.assertTrue(self.reserve_advice(plan)[0]['started'])

    def test_different_authors_are_not_duplicate_memory(self):
        self.store.add_note(self.project, 'decision', 'same title', 'same words', 'claude')
        self.store.add_note(self.project, 'decision', 'same title', 'same words', 'codex')
        self.assertNotIn('duplicates', [item['kind'] for item in self.plan()['items']])

    def test_status_is_readonly_even_without_feature_tables(self):
        with patch.object(org, 'Store', side_effect=AssertionError('poll opened a writer')):
            self.assertIsNone(org.read(self.path, self.project)['plan'])
        missing = str(Path(self.tmp.name) / 'absent.db')
        self.assertEqual(org.read(missing, self.project), {'plan': None, 'history': None})
        self.assertFalse(Path(missing).exists())
        core = str(Path(self.tmp.name) / 'core.db')
        Store(core).close()
        self.assertEqual(org.read(core, self.project), {'plan': None, 'history': None})
        with closing(sqlite3.connect(core)) as db:
            self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='studio_organize_plans'").fetchone())


if __name__ == '__main__':
    unittest.main()
