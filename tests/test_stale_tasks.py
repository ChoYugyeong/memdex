"""Open goals nobody has touched for two weeks are named in one line of the brief, not listed.

On the author's machine 59 of 92 open tasks were older than that, and every session start spent its
ledger lines on month-old goals. Nothing is closed: `memdex task stale` lists them for the user.
"""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import os
import shutil
import tempfile
import time
import unittest
from unittest import mock

from memdex import cli
from memdex import project as projects
from memdex.store import Store
from memdex.tools import render_brief, render_task_overview, stale_goals

DAY = 86400


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.db_path = os.path.join(self.tmp, "memdex.db")
        self.store = Store(self.db_path)
        self.addCleanup(self.store.close)
        patcher = mock.patch.object(projects, "git", return_value=None)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("MEMDEX_TASK_STALE_DAYS", None)
        self.shop = self.project("shop")

    def project(self, name):
        root = os.path.join(self.tmp, name)
        os.makedirs(root)
        return projects.resolve(root)

    def task(self, title, days_ago=0.0, parent=None, project=None, owner=""):
        task_id = self.store.create_task(project or self.shop, "codex", title, "it works", parent, owner)
        self.age(task_id, days_ago)
        return task_id

    def age(self, task_id, days_ago):
        then = time.time() - days_ago * DAY
        self.store.db.execute("UPDATE tasks SET created_at=?, updated_at=? WHERE id=?", (then, then, task_id))
        self.store.db.commit()

    def rows(self, project=None):
        return self.store.task_rows(project or self.shop)


class OverviewTests(Base):
    def test_stale_goals_are_named_in_one_line_and_fresh_ones_keep_their_lines(self):
        old = [self.task(f"Old goal {i}", days_ago=30) for i in range(3)]
        fresh = self.task("Ship the tax API", days_ago=1, owner="claude")
        folded = render_task_overview(self.rows(), fold_stale=True)
        self.assertIn(f"#{fresh} [todo] Ship the tax API · owner=claude", folded)
        for task_id in old:
            self.assertNotIn(f"#{task_id} [todo]", folded)
        self.assertIn(f"3 open goal(s) untouched for 14+ days (#{old[0]}, #{old[1]}, #{old[2]}): not listed", folded)
        self.assertEqual(len(folded.splitlines()), 2)
        unfolded = render_task_overview(self.rows())
        self.assertIn(f"#{old[0]} [todo] Old goal 0", unfolded)  # handoffs and message context are unchanged
        self.assertNotIn("untouched", unfolded)

    def test_a_goal_is_as_fresh_as_the_newest_task_under_it(self):
        root = self.task("Migrate checkout", days_ago=40)
        self.task("Old step", days_ago=40, parent=root)
        step = self.task("New step", days_ago=40, parent=root)
        self.assertEqual([g["root"]["id"] for g in stale_goals(self.rows())], [root])
        self.age(step, 2)  # someone touched a child two days ago
        self.assertEqual(stale_goals(self.rows()), [])
        self.assertIn(f"#{root} [todo] Migrate checkout", render_task_overview(self.rows(), fold_stale=True))

    def test_only_stale_goals_leave_just_the_fold_line_and_many_are_counted(self):
        ids = [self.task(f"Old {i}", days_ago=20) for i in range(9)]
        text = render_task_overview(self.rows(), fold_stale=True)
        self.assertEqual(len(text.splitlines()), 1)
        self.assertTrue(text.startswith("9 open goal(s) untouched for 14+ days ("))
        self.assertIn(f"#{ids[5]} +3)", text)
        self.assertNotIn("more open goal(s)", text)

    def test_finished_goals_are_never_stale_and_zero_days_turns_it_off(self):
        done = self.task("Done long ago", days_ago=60)
        self.store.db.execute("UPDATE tasks SET status='self_verified' WHERE id=?", (done,))
        self.store.db.commit()
        old = self.task("Still open", days_ago=60)
        self.assertEqual([g["root"]["id"] for g in stale_goals(self.rows())], [old])
        with mock.patch.dict(os.environ, {"MEMDEX_TASK_STALE_DAYS": "0"}):
            self.assertEqual(stale_goals(self.rows()), [])
            self.assertIn(f"#{old} [todo] Still open", render_task_overview(self.rows(), fold_stale=True))
        with mock.patch.dict(os.environ, {"MEMDEX_TASK_STALE_DAYS": "90"}):
            self.assertEqual(stale_goals(self.rows()), [])

    def test_the_brief_folds_them(self):
        old = self.task("Old goal", days_ago=30)
        fresh = self.task("Live goal", days_ago=0)
        brief = render_brief(self.store, self.shop, "claude@shop", home=self.tmp)
        self.assertIn(f"#{fresh} [todo] Live goal", brief)
        self.assertNotIn(f"#{old} [todo] Old goal", brief)
        self.assertIn(f"1 open goal(s) untouched for 14+ days (#{old})", brief)


class CliTests(Base):
    def run_cli(self, *argv, path=None):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["--db", self.db_path, "task", "stale", *argv, "--path", path or self.shop.root])
        return code, out.getvalue(), err.getvalue()

    def test_lists_this_projects_stale_goals_with_age_and_changes_nothing(self):
        root = self.task("Migrate checkout", days_ago=31, owner="codex")
        self.task("Step", days_ago=31, parent=root)
        self.task("Live goal", days_ago=1)
        before = [tuple(r) for r in self.store.db.execute("SELECT id, status, updated_at FROM tasks ORDER BY id")]
        code, out, _ = self.run_cli()
        self.assertEqual(code, 0)
        self.assertIn("1 open goal(s) in shop untouched for 14+ days:", out)
        self.assertRegex(out, rf"#{root} \[todo\] 3[01]d · owner=codex · Migrate checkout  \(\+1 open under it\)")
        self.assertNotIn("Live goal", out)
        self.assertIn("nothing is closed automatically", out)
        after = [tuple(r) for r in self.store.db.execute("SELECT id, status, updated_at FROM tasks ORDER BY id")]
        self.assertEqual(before, after)

    def test_days_narrows_or_widens_and_nothing_stale_says_so(self):
        self.task("Ten days old", days_ago=10)
        self.assertIn("no open goal in shop has gone 14+ days", self.run_cli()[1])
        self.assertIn("1 open goal(s) in shop untouched for 7+ days", self.run_cli("--days", "7")[1])

    def test_all_counts_every_project_largest_first(self):
        game = self.project("game")
        for i in range(3):
            self.task(f"Old game goal {i}", days_ago=20, project=game)
        self.task("Old shop goal", days_ago=20)
        self.task("Live shop goal", days_ago=0)
        code, out, _ = self.run_cli("--all")
        self.assertEqual(code, 0)
        lines = out.splitlines()
        self.assertEqual(lines[0], "4 open goal(s) untouched for 14+ days in 2 project(s):")
        self.assertRegex(lines[1], r"^\s+3  game  \(#")
        self.assertRegex(lines[2], r"^\s+1  shop  \(#")


if __name__ == "__main__":
    unittest.main()
