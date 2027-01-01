"""A project folder that moved keeps its history: `memdex relocate` re-keys the records.

The key is the folder's real path, so moving a project to another drive and leaving a
junction behind gave every agent an empty brief while the old key kept the notes.
"""

import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest

from memdex import project as projects
from memdex import relocate
from memdex.cli import main
from memdex.project import Project
from memdex.store import Store


def project(folder):
    return projects.resolve(folder)


def renamed(found, key):
    """The same project as it was recorded before the move."""
    return Project(root=key, key=key, name=found.name, is_git=False)


class MoveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.store = Store(os.path.join(self.tmp, "memdex.db"))
        self.addCleanup(self.store.db.close)
        self.home = os.path.join(self.tmp, "now")
        os.makedirs(self.home)
        self.new = project(self.home)
        self.old = renamed(self.new, os.path.normcase(os.path.join(self.tmp, "before")))

    def count(self, table, key):
        return self.store.db.execute(f"SELECT COUNT(*) FROM {table} WHERE project=?", (key,)).fetchone()[0]

    def test_records_follow_the_project_and_stay_searchable(self):
        note = self.store.add_note(self.old, "decision", "ferret migration", "the ferret table moved", "claude")
        task = self.store.create_task(self.old, "claude", "ship ferret", "ferret is live")
        self.store.post(self.old, "claude", "ferret status?", to="gpt")
        self.store.db.commit()
        self.assertFalse(self.store.search(self.new, "ferret"))

        report = relocate.apply(self.store.db, [(self.old.key, self.new.key)])[0]

        self.assertEqual(report["moved"]["notes"], 1)
        self.assertEqual(report["moved"]["tasks"], 1)
        self.assertEqual(report["moved"]["messages"], 1)
        for table in ("notes", "tasks", "messages", "task_events"):
            self.assertEqual(self.count(table, self.old.key), 0, table)
        hits = self.store.search(self.new, "ferret")
        self.assertTrue(any(str(note) in json.dumps(hit, default=str) for hit in hits), hits)
        self.assertEqual(self.store.db.execute("SELECT project FROM tasks WHERE id=?", (task,)).fetchone()[0],
                         self.new.key)

    def test_an_edited_file_still_finds_the_summary_written_before_the_move(self):
        # A summary is tied to its file by "<project key>::<path>". Left under the old key, the first edit
        # after a move lost the previous summary and the list of symbols that changed.
        path = os.path.join(self.home, "a.py")
        with open(path, "w", encoding="utf-8") as f:
            f.write("def f():\n    return 1\n\ndef g():\n    return 2\n")
        self.store.save_summary(self.new, "a.py", "the a module", "claude")
        self.store.db.execute("UPDATE summaries SET path_hint=?", (self.old.key + "::a.py",))  # as before the move
        self.store.db.commit()
        report = relocate.apply(self.store.db, [(self.old.key, self.new.key)])[0]
        self.assertEqual(report["moved"].get("summaries"), 1)
        with open(path, "w", encoding="utf-8") as f:
            f.write("def f():\n    return 100\n\ndef g():\n    return 2\n")
        info = self.store.file_info(self.new, "a.py")
        self.assertEqual(info["stale_summary"]["summary"], "the a module")
        self.assertEqual(info["symbol_diff"]["changed"], ["f"])

    def test_state_under_the_new_key_wins_but_read_mail_stays_read(self):
        db = self.store.db
        db.executemany("INSERT INTO cursors VALUES(?,?,?)",
                       [(self.old.key, "claude", 90), (self.new.key, "claude", 40), (self.old.key, "gpt", 7)])
        db.executemany("INSERT INTO sessions VALUES(?,?,?,?)",
                       [(self.old.key, "claude", 1, 2), (self.new.key, "claude", 3, 4)])
        db.executemany("INSERT INTO search_stats VALUES(?,?,?,?)",
                       [(self.old.key, "searches", 5, 1), (self.new.key, "searches", 2, 1)])
        db.commit()

        report = relocate.apply(db, [(self.old.key, self.new.key)])[0]

        cursors = dict(db.execute("SELECT agent, last_id FROM cursors WHERE project=?", (self.new.key,)).fetchall())
        self.assertEqual(cursors, {"claude": 90, "gpt": 7})
        self.assertEqual(db.execute("SELECT started_at FROM sessions WHERE project=?", (self.new.key,)).fetchone()[0], 3)
        self.assertEqual(db.execute("SELECT value FROM search_stats WHERE project=?", (self.new.key,)).fetchone()[0], 7)
        self.assertEqual(report["merged"], {"cursors": 1, "search_stats": 1, "sessions": 1})
        for table in ("cursors", "sessions", "search_stats"):
            self.assertEqual(self.count(table, self.old.key), 0, table)

    def test_a_colliding_retry_key_never_costs_a_message(self):
        db = self.store.db
        for key in (self.old.key, self.new.key):
            db.execute("INSERT INTO messages(project,sender,recipient,body,created_at,sender_route,request_key) "
                       "VALUES(?,?,?,?,?,?,?)", (key, "claude", "gpt", "hello from " + key, 1, "route:x", "same"))
        db.commit()

        relocate.apply(db, [(self.old.key, self.new.key)])

        self.assertEqual(self.count("messages", self.new.key), 2)
        self.assertEqual(self.count("messages", self.old.key), 0)

    def test_all_pairs_land_or_none(self):
        self.store.add_note(self.old, "note", "kept", "body", "claude")
        self.store.db.commit()
        with self.assertRaises(ValueError):
            relocate.apply(self.store.db, [(self.old.key, self.new.key), ("same", "same")])
        self.assertEqual(self.count("notes", self.old.key), 1)
        self.assertEqual(self.count("notes", self.new.key), 0)

    def test_studio_groups_name_the_new_key_once(self):
        db = self.store.db
        db.execute("CREATE TABLE studio_project_prefs (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        prefs = {"groups": {"g1": {"members": [self.old.key, self.new.key, "elsewhere"]}},
                 "pins": {self.old.key: True}}
        db.execute("INSERT INTO studio_project_prefs VALUES(?,?)", (relocate.PREFS_KEY, json.dumps(prefs)))
        self.store.add_note(self.old, "note", "n", "b", "claude")
        db.commit()

        relocate.apply(db, [(self.old.key, self.new.key)])

        after = json.loads(db.execute("SELECT value FROM studio_project_prefs").fetchone()[0])
        self.assertEqual(after["groups"]["g1"]["members"], [self.new.key, "elsewhere"])
        self.assertEqual(after["pins"], {self.new.key: True})


class MovedFolderTests(unittest.TestCase):
    """The old path was left behind as a link, the way a drive move with a junction leaves it."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.db = os.path.join(self.tmp, "memdex.db")
        self.home = os.path.join(self.tmp, "drive-g", "app")
        os.makedirs(self.home)
        self.link = os.path.join(self.tmp, "drive-c-app")
        try:
            if os.name == "nt":
                import _winapi
                _winapi.CreateJunction(self.home, self.link)
            else:
                os.symlink(self.home, self.link, target_is_directory=True)
        except (OSError, AttributeError, ImportError) as exc:
            self.skipTest(f"cannot create a directory link here: {exc}")
        self.addCleanup(lambda: os.path.lexists(self.link) and os.unlink(self.link))
        self.new = project(self.home)
        self.old_key = os.path.normcase(self.link)
        with contextlib.closing(Store(self.db)) as store:
            store.add_note(renamed(self.new, self.old_key), "handoff", "before the move", "body", "claude")
            store.add_note(self.new, "note", "after the move", "body", "claude")
            store.db.commit()

    def run_cli(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(["--db", self.db, "relocate", *args])
        return code, out.getvalue()

    def keys(self):
        with contextlib.closing(Store(self.db)) as store:
            return relocate.keys(store.db)

    def test_listing_changes_nothing(self):
        code, text = self.run_cli()
        self.assertEqual(code, 0)
        self.assertIn(self.old_key, text)
        self.assertIn(self.new.key, text)
        self.assertIn("Nothing was changed", text)
        self.assertIn(self.old_key, self.keys())

    def test_apply_backs_up_then_moves_and_is_safe_to_repeat(self):
        code, text = self.run_cli("--apply")
        self.assertEqual(code, 0, text)
        self.assertIn("backup:", text)
        self.assertTrue(os.listdir(os.path.join(self.tmp, "backups")))
        self.assertNotIn(self.old_key, self.keys())
        with contextlib.closing(Store(self.db)) as store:
            self.assertEqual(store.db.execute("SELECT COUNT(*) FROM notes WHERE project=?",
                                              (self.new.key,)).fetchone()[0], 2)
        code, text = self.run_cli("--apply")
        self.assertEqual(code, 0)
        self.assertIn("nothing to relocate", text)

    def test_a_folder_moved_without_a_link_is_paired_by_hand(self):
        gone = os.path.normcase(os.path.join(self.tmp, "gone"))
        with contextlib.closing(Store(self.db)) as store:
            store.add_note(renamed(self.new, gone), "note", "orphan", "body", "claude")
            store.db.commit()
        code, text = self.run_cli("--from", gone, "--to", self.home, "--apply", "--no-backup")
        self.assertEqual(code, 0, text)
        self.assertNotIn(gone, self.keys())
        code, text = self.run_cli("--from", gone, "--to", self.home)
        self.assertEqual(code, 1)
        self.assertIn("nothing is recorded", text)
        code, _ = self.run_cli("--from", gone)
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
