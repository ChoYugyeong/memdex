"""A task can be dropped: closed with a reason, without anyone claiming it was done.

Before this the only way to close work nobody needed any more was to report and verify it, which is
a false record, so obsolete goals stayed open for months. Schema v20 adds the status; the status
column has a CHECK constraint, so the table is rebuilt.
"""
from contextlib import closing, redirect_stderr, redirect_stdout
from io import StringIO
import os
import shutil
import sqlite3
import tempfile
import time
import unittest
from unittest import mock

from memdex import board, cli
from memdex import project as projects
from memdex.store import MIGRATIONS, SCHEMA_VERSION, Store
from memdex.tools import Session, open_goals, render_brief, render_task_overview, render_task_tree, stale_goals


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.db_path = os.path.join(self.tmp, "memdex.db")
        patcher = mock.patch.object(projects, "git", return_value=None)
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in ("MEMDEX_AGENT", "MEMDEX_TASK_STALE_DAYS"):
            old = os.environ.pop(name, None)
            if old is not None:
                self.addCleanup(os.environ.__setitem__, name, old)
        self.root = os.path.join(self.tmp, "shop")
        os.makedirs(self.root)
        self.project = projects.resolve(self.root)

    def open(self):
        self.store = Store(self.db_path)
        self.addCleanup(self.store.close)
        return self.store

    def session(self, agent="codex"):
        session = Session(self.store, agent_name=agent)
        session.cwd = self.root
        return session

    def task(self, title, parent=None, owner="", agent="codex"):
        return self.store.create_task(self.project, agent, title, "it works", parent, owner)

    def status(self, task_id):
        return self.store.db.execute("SELECT status FROM tasks WHERE id=?", (task_id,)).fetchone()[0]

    def row(self, task_id):
        return dict(self.store.db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone())

    def finish(self, session, task_id):
        session.tasks("start", task_id)
        session.tasks("report", task_id, evidence="ran it")
        session.tasks("verify", task_id, evidence="looked at the output")


class MigrationTests(Base):
    def old_database(self, rows, version=17):
        """A database as memdex 0.8.0 (v17) or 0.9.0 (v19, tasks carry a uid) left it: the v11 task table."""
        Store(self.db_path).close()
        with closing(sqlite3.connect(self.db_path)) as db:
            db.execute("DROP TABLE tasks")
            db.executescript(MIGRATIONS[11])
            if version >= 19:
                db.execute("ALTER TABLE tasks ADD COLUMN uid TEXT")
                db.execute("CREATE UNIQUE INDEX tasks_uid ON tasks(uid) WHERE uid IS NOT NULL")
            self.assertNotIn("dropped", db.execute("SELECT sql FROM sqlite_master WHERE name='tasks'").fetchone()[0])
            for task_id, parent, title, status in rows:
                db.execute("INSERT INTO tasks(id,project,parent_id,title,criterion,owner,status,blocker,report_evidence,"
                           "verification_evidence,reporter,verifier,created_by,created_at,updated_at,reported_at,verified_at) "
                           "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                           (task_id, self.project.key, parent, title, "accept " + title, "codex", status,
                            "waiting on a key" if status == "blocked" else "", "ran the suite", "read the diff",
                            "codex", "claude", "codex", 1000.0 + task_id, 2000.0 + task_id, 1500.0, 1800.0))
                db.execute("INSERT INTO task_events(project,task_id,actor,action,detail,created_at) "
                           "VALUES(?,?,'codex','created','{}',?)", (self.project.key, task_id, 1000.0 + task_id))
            if version >= 19:
                db.execute("UPDATE tasks SET uid='uid-' || id")
            db.execute(f"PRAGMA user_version={version}")
            db.commit()

    def v17_database(self, rows):
        self.old_database(rows, 17)

    def test_a_v19_database_keeps_each_tasks_uid_and_the_index_on_it(self):
        self.old_database([(3, None, "Goal", "in_progress"), (7, 3, "Step", "reported")], 19)
        store = self.open()
        self.assertEqual(store.schema_version, SCHEMA_VERSION)
        self.assertEqual([tuple(r) for r in store.db.execute("SELECT id,uid,status FROM tasks ORDER BY id")],
                         [(3, "uid-3", "in_progress"), (7, "uid-7", "reported")])
        indexes = {r[0] for r in store.db.execute("SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='tasks'")}
        self.assertLessEqual({"tasks_uid", "tasks_project_parent", "tasks_project_status"}, indexes)
        with self.assertRaises(sqlite3.IntegrityError):  # the uid is still unique
            store.db.execute("UPDATE tasks SET uid='uid-3' WHERE id=7")
        self.session().tasks("drop", 7, reason="no longer needed")
        self.assertEqual(self.row(7)["uid"], "uid-7")

    def test_a_v17_database_is_rebuilt_with_every_task_kept(self):
        rows = [(3, None, "Goal", "in_progress"), (7, 3, "Step", "blocked"), (8, 3, "Checked step", "verified"),
                (40, None, "한글 제목", "reported")]
        self.v17_database(rows)
        with closing(sqlite3.connect(self.db_path)) as db:
            before = db.execute("SELECT id,project,parent_id,title,criterion,owner,status,blocker,report_evidence,"
                                "verification_evidence,reporter,verifier,created_by,created_at,updated_at,reported_at,"
                                "verified_at FROM tasks ORDER BY id").fetchall()
        store = self.open()
        self.assertEqual(store.schema_version, SCHEMA_VERSION)
        self.assertGreaterEqual(SCHEMA_VERSION, 20)
        after = store.db.execute("SELECT id,project,parent_id,title,criterion,owner,status,blocker,report_evidence,"
                                 "verification_evidence,reporter,verifier,created_by,created_at,updated_at,reported_at,"
                                 "verified_at FROM tasks ORDER BY id").fetchall()
        self.assertEqual([tuple(r) for r in after], before)
        self.assertEqual({(r["drop_reason"], r["dropper"]) for r in store.db.execute("SELECT * FROM tasks")}, {("", "")})
        self.assertEqual(store.db.execute("SELECT count(*) FROM task_events").fetchone()[0], 4)
        self.assertIsNone(store.db.execute("SELECT 1 FROM sqlite_master WHERE name='tasks_v20'").fetchone())
        # the rebuilt table is the table a new database gets, indexes included
        with closing(Store(":memory:")) as fresh:
            def shape(db):
                return ([tuple(r)[1:] for r in db.execute("PRAGMA table_info(tasks)")],
                        sorted(r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='index' "
                                                        "AND tbl_name='tasks' AND name NOT LIKE 'sqlite_%'")))
            self.assertEqual(shape(store.db), shape(fresh.db))
        # ids continue after the highest one, and the new status is accepted while nonsense still is not
        new = self.task("Next")
        self.assertEqual(new, 41)
        self.session().tasks("drop", 7, reason="the vendor closed the API")
        self.assertEqual(self.status(7), "dropped")
        with self.assertRaises(sqlite3.IntegrityError):
            store.db.execute("UPDATE tasks SET status='cancelled' WHERE id=3")

    def test_opening_again_or_from_a_second_process_changes_nothing(self):
        self.v17_database([(1, None, "Goal", "todo")])
        first = self.open()
        sql = first.db.execute("SELECT sql FROM sqlite_master WHERE name='tasks'").fetchone()[0]
        self.session().tasks("drop", 1, reason="not needed")
        with closing(Store(self.db_path)) as second:
            second._allow_dropped_tasks()
            self.assertEqual(second.db.execute("SELECT sql FROM sqlite_master WHERE name='tasks'").fetchone()[0], sql)
            self.assertEqual(second.db.execute("SELECT status,drop_reason FROM tasks").fetchone()[:], ("dropped", "not needed"))

    def test_a_copy_that_lost_rows_is_refused_and_the_old_table_stays(self):
        self.old_database([(1, None, "Goal", "todo"), (2, None, "Other", "todo")], 19)
        real, connect = sqlite3.Connection.execute, sqlite3.connect

        class Lossy(sqlite3.Connection):
            def execute(self, sql, *args):
                if sql.startswith("INSERT INTO tasks_v20"):
                    sql += " WHERE id=1"
                return real(self, sql, *args)

        with mock.patch("memdex.store.sqlite3.connect", lambda *a, **k: connect(*a, factory=Lossy, **k)):
            with self.assertRaisesRegex(RuntimeError, "nothing was changed"):
                Store(self.db_path)
        with closing(sqlite3.connect(self.db_path)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM tasks").fetchone()[0], 2)
            self.assertNotIn("dropped", db.execute("SELECT sql FROM sqlite_master WHERE name='tasks'").fetchone()[0])
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 19)
        self.open()  # and the next open finishes the job
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM tasks").fetchone()[0], 2)
        self.assertEqual(self.store.schema_version, SCHEMA_VERSION)


class DropTests(Base):
    def setUp(self):
        super().setUp()
        self.open()

    def test_drop_needs_a_reason_and_records_who_and_why(self):
        s = self.session("claude")
        task = self.task("Wire the old vendor API", owner="codex")
        with self.assertRaisesRegex(ValueError, "requires the reason"):
            s.tasks("drop", task)
        self.assertEqual(self.status(task), "todo")
        out = s.tasks("drop", task, reason="vendor shut the API down in November")
        self.assertIn(f"task #{task}: dropped (closed as not needed, not as done)", out)
        self.assertIn(f"dropped by {s.agent} as no longer needed, not done: vendor shut the API down in November", out)
        row = self.row(task)
        self.assertEqual((row["status"], row["dropper"], row["drop_reason"]),
                         ("dropped", s.agent, "vendor shut the API down in November"))
        self.assertEqual((row["reporter"], row["verifier"], row["verified_at"]), ("", "", None))
        last = self.store.task_events(self.project, task)[-1]
        self.assertEqual((last["actor"], last["action"], last["detail"]),
                         (s.agent, "drop", "vendor shut the API down in November"))
        with self.assertRaisesRegex(ValueError, "already dropped"):
            s.tasks("drop", task, reason="again")

    def test_open_work_in_any_state_can_be_dropped_but_checked_work_cannot(self):
        s = self.session()
        todo, started, blocked, reported, checked = (self.task(n) for n in "abcde")
        s.tasks("start", started)
        s.tasks("block", blocked, reason="no key")
        s.tasks("start", reported)
        s.tasks("report", reported, evidence="ran it")
        self.finish(s, checked)
        for task in (todo, started, blocked, reported):
            s.tasks("drop", task, reason="superseded")
            self.assertEqual(self.status(task), "dropped")
        with self.assertRaisesRegex(ValueError, "checked work stays checked"):
            s.tasks("drop", checked, reason="superseded")
        self.assertEqual(self.status(checked), "self_verified")
        # a dropped task takes no other transition until it is reopened, and says who closed it and why
        for action, extra in (("start", {}), ("block", {"reason": "x"}), ("report", {"evidence": "x"}),
                              ("verify", {"evidence": "x"}), ("assign", {"owner": "claude"})):
            with self.assertRaisesRegex(ValueError, rf"task #{todo} was dropped by {s.agent} as no longer needed "
                                                    r"\(superseded\); if it is needed after all, reopen it"):
                s.tasks(action, todo, **extra)
        self.assertEqual(self.status(todo), "dropped")

    def test_dropping_a_goal_drops_the_open_work_under_it_and_keeps_checked_work(self):
        s = self.session()
        goal = self.task("Migrate checkout")
        done, step = self.task("Schema", goal), self.task("Cutover", goal)
        deep = self.task("Rehearsal", step)
        other = self.task("Unrelated goal")
        self.finish(s, done)
        out = s.tasks("drop", goal, reason="the migration was cancelled")
        self.assertIn("2 open task(s) under it dropped too", out)
        self.assertEqual([self.status(t) for t in (goal, done, step, deep, other)],
                         ["dropped", "self_verified", "dropped", "dropped", "todo"])
        self.assertEqual(self.row(deep)["drop_reason"], f"dropped with #{goal}: the migration was cancelled")
        event = self.store.task_events(self.project, deep)[-1]
        self.assertEqual((event["action"], event["detail"]), ("auto_dropped", f"parent task #{goal} dropped"))

    def test_reopen_brings_a_dropped_task_back_as_todo_and_reopens_what_is_above_it(self):
        s = self.session()
        goal = self.task("Migrate checkout")
        step = self.task("Cutover", goal)
        s.tasks("drop", goal, reason="cancelled")
        with self.assertRaisesRegex(ValueError, "requires a reason"):
            s.tasks("reopen", step)
        s.tasks("reopen", step, reason="the migration is back on")
        row = self.row(step)
        self.assertEqual((row["status"], row["drop_reason"], row["dropper"]), ("todo", "", ""))
        parent = self.row(goal)
        self.assertEqual((parent["status"], parent["drop_reason"]), ("in_progress", ""))
        self.assertEqual(self.store.task_events(self.project, goal)[-1]["action"], "auto_reopened")
        s.tasks("start", step)  # and it works like any other task again
        self.assertEqual(self.status(step), "in_progress")

    def test_reopening_a_goal_leaves_what_was_dropped_with_it_dropped(self):
        s = self.session()
        goal = self.task("Goal")
        step = self.task("Step", goal)
        s.tasks("drop", goal, reason="cancelled")
        s.tasks("reopen", goal, reason="needed after all")
        self.assertEqual((self.status(goal), self.status(step)), ("todo", "dropped"))

    def test_new_work_under_a_dropped_goal_reopens_it(self):
        s = self.session()
        goal = self.task("Goal")
        s.tasks("drop", goal, reason="cancelled")
        self.task("New step", goal)
        self.assertEqual((self.status(goal), self.row(goal)["drop_reason"]), ("in_progress", ""))

    def test_a_goal_can_be_reported_once_its_remaining_children_are_dropped(self):
        s = self.session()
        goal = self.task("Ship the report")
        done, extra = self.task("Write it", goal), self.task("Translate it", goal)
        s.tasks("start", goal)
        self.finish(s, done)
        with self.assertRaisesRegex(ValueError, "unchecked children"):
            s.tasks("report", goal, evidence="sent")
        s.tasks("drop", extra, reason="the client reads English")
        out = s.tasks("report", goal, evidence="sent the PDF")
        self.assertIn("(1/1 leaf tasks checked, 1 dropped)", out)
        self.assertEqual(self.status(goal), "reported")

    def test_a_chat_cannot_be_bound_to_a_dropped_task(self):
        s = self.session()
        task = self.task("Goal")
        s.tasks("drop", task, reason="cancelled")
        with self.assertRaisesRegex(ValueError, "open task"):
            self.store.register_route(self.project, "route:" + "ab" * 16, "codex", task_id=task)


class ViewTests(Base):
    def setUp(self):
        super().setUp()
        self.open()

    def age(self, task_id, days):
        then = time.time() - days * 86400
        self.store.db.execute("UPDATE tasks SET created_at=?, updated_at=? WHERE id=?", (then, then, task_id))
        self.store.db.commit()

    def test_dropped_goals_leave_the_brief_and_the_stale_list(self):
        s = self.session()
        old, live = self.task("Month-old goal"), self.task("Live goal")
        self.age(old, 30)
        rows = self.store.task_rows(self.project)
        self.assertEqual([g["root"]["id"] for g in stale_goals(rows)], [old])
        s.tasks("drop", old, reason="superseded by the live goal")
        self.age(old, 30)
        rows = self.store.task_rows(self.project)
        self.assertEqual([g["root"]["id"] for g in open_goals(rows)], [live])
        self.assertEqual(stale_goals(rows), [])
        brief = render_brief(self.store, self.project, "claude@shop", home=self.tmp)
        self.assertIn(f"#{live} [todo] Live goal", brief)
        self.assertNotIn("Month-old goal", brief)
        self.assertNotIn("untouched", brief)

    def test_a_dropped_leaf_is_not_counted_as_checked_or_as_open(self):
        s = self.session()
        goal = self.task("Goal")
        a, b, c = (self.task(n, goal) for n in ("Done part", "Open part", "Dropped part"))
        self.finish(s, a)
        s.tasks("drop", c, reason="out of scope")
        overview = render_task_overview(self.store.task_rows(self.project))
        self.assertIn(f"#{goal} [in_progress] Goal — 1/2 leaf checks, 1 dropped", overview)
        self.assertIn(f"#{b} [todo] Open part", overview)
        self.assertNotIn("Dropped part", overview)
        self.assertIn("(1/2 leaf tasks checked, 1 dropped)", s.tasks("status", goal))

    def test_list_and_status_show_dropped_work_with_its_reason(self):
        s = self.session("claude")
        task = self.task("Wire the old API")
        s.tasks("drop", task, reason="vendor closed it")
        tree = render_task_tree(self.store.task_rows(self.project))
        self.assertIn(f"#{task} [dropped] Wire the old API", tree)
        self.assertIn("  dropped: vendor closed it", tree)
        self.assertIn(f"task #{task} [dropped]: Wire the old API\ndropped by {s.agent} as no longer needed, not done: "
                      "vendor closed it", s.tasks("status", task))
        self.assertIn(f"{s.agent} drop: vendor closed it", s.tasks("history", task))

    def test_the_tool_lists_drop(self):
        tool = next(t for t in self.session().tools() if t.name == "tasks")
        for full in (True, False):  # the lean default profile lists it too
            self.assertIn("drop", tool.schema(full)["inputSchema"]["properties"]["action"]["enum"])

    def test_the_board_carries_the_reason_and_still_reads_a_database_without_the_columns(self):
        s = self.session("claude")
        task, open_task = self.task("Wire the old API"), self.task("Live goal")
        s.tasks("drop", task, reason="vendor closed it")
        tasks = {t["id"]: dict(t) for t in board.snapshot(self.db_path, self.project, 12).tasks}
        self.assertEqual((tasks[task]["status"], tasks[task]["drop_reason"], tasks[task]["dropper"]),
                         ("dropped", "vendor closed it", s.agent))
        self.assertEqual(list(tasks)[0], open_task)  # open work first, dropped last
        self.store.close()
        with closing(sqlite3.connect(self.db_path)) as db:  # what an older memdex wrote
            db.execute("DROP TABLE tasks")
            db.executescript(MIGRATIONS[11])
            db.execute("INSERT INTO tasks(project,title,criterion,created_by,created_at,updated_at) "
                       "VALUES(?,'Old','ok','codex',1,1)", (self.project.key,))
            db.commit()
        old = board.snapshot(self.db_path, self.project, 12).tasks
        self.assertEqual([(t["title"], t["drop_reason"]) for t in old], [("Old", "")])


class CliTests(Base):
    def setUp(self):
        super().setUp()
        self.open()

    def run_cli(self, *argv):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["--db", self.db_path, "task", *argv, "--agent", "claude", "--path", self.root])
        return code, out.getvalue(), err.getvalue()

    def test_task_drop_closes_a_task_and_refuses_without_a_reason(self):
        task = self.task("Wire the old API")
        code, _, err = self.run_cli("drop", str(task))
        self.assertEqual(code, 1)
        self.assertIn("task unchanged: dropping a task requires the reason", err)
        code, out, _ = self.run_cli("drop", f"#{task}", "--reason", "vendor closed it")
        self.assertEqual(code, 0)
        self.assertIn(f"task #{task}: dropped", out)
        self.assertEqual(self.status(task), "dropped")
        code, out, _ = self.run_cli("reopen", str(task), "--reason", "vendor reopened it")
        self.assertEqual((code, self.status(task)), (0, "todo"))

    def test_several_tasks_can_be_dropped_with_one_reason(self):
        a, b, done = self.task("Old A"), self.task("Old B"), self.task("Checked")
        self.finish(self.session(), done)
        code, out, err = self.run_cli("drop", f"{a}, #{b},{a}", "--reason", "the client left")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.count("dropped (closed as not needed"), 2)
        self.assertEqual([self.row(t)["drop_reason"] for t in (a, b)], ["the client left"] * 2)
        # one that cannot be dropped is named and left alone; the rest still go
        c = self.task("Old C")
        code, out, err = self.run_cli("drop", f"{done},{c},999", "--reason", "the client left")
        self.assertEqual(code, 1)
        self.assertIn(f"task #{c}: dropped", out)
        self.assertIn(f"task unchanged: task #{done} is self_verified; checked work stays checked", err)
        self.assertIn("task unchanged: task #999 was not found", err)
        self.assertIn("1 of 3 dropped.", err)
        self.assertEqual((self.status(done), self.status(c)), ("self_verified", "dropped"))
        # nothing changes without a reason, or when the list is not a list of ids
        d = self.task("Old D")
        self.assertEqual(self.run_cli("drop", f"{d},{a}")[0], 1)
        self.assertEqual(self.run_cli("drop", f"{d},soon", "--reason", "x")[0], 2)
        self.assertEqual(self.status(d), "todo")

    def test_the_stale_list_says_how_to_drop(self):
        task = self.task("Month-old goal")
        self.store.db.execute("UPDATE tasks SET updated_at=updated_at-30*86400, created_at=created_at-30*86400")
        self.store.db.commit()
        code, out, _ = self.run_cli("stale")
        self.assertIn(f"#{task} [todo] 30d", out)
        self.assertIn('memdex task drop ID --reason "..."', out)
        self.assertIn("several at once: drop 28,57,84", out)
        self.run_cli("drop", str(task), "--reason", "no longer needed")
        self.assertIn("no open goal in shop has gone 14+ days", self.run_cli("stale")[1])


if __name__ == "__main__":
    unittest.main()
