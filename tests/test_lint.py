"""memdex lint: mechanical note checks that report and change nothing."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
import shutil
import tempfile
import time
import unittest
from unittest import mock

from memdex import cli, lint
from memdex import project as projects
from memdex.store import Store


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        patcher = mock.patch.object(projects, "git", return_value=None)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.root = os.path.join(self.tmp, "demo")
        os.makedirs(self.root)
        self.file = os.path.join(self.root, "app.py")
        with open(self.file, "w", encoding="utf-8") as f:
            f.write("x = 1\n")
        self.db = os.path.join(self.tmp, "memdex.db")
        self.store = Store(self.db)
        self.addCleanup(self.store.close)
        self.project = projects.resolve(self.root)

    def note(self, title, body="", kind="note", files=None, **kw):
        return self.store.add_note(self.project, kind, title, body, "tester", files, **kw)

    def age(self, nid, days):
        with self.store.db:
            self.store.db.execute("UPDATE notes SET created_at=? WHERE id=?",
                                  (time.time() - days * 86400, nid))


class RuleTests(Base):
    def test_a_note_citing_a_deleted_file_is_flagged_and_nothing_changes(self):
        nid = self.note("uses app.py", files=["app.py"])
        self.assertEqual(lint.run(self.store, self.project)["dangling"], [])
        os.remove(self.file)
        found = lint.run(self.store, self.project)
        self.assertEqual([(n["id"], n["missing"]) for n in found["dangling"]], [(nid, ["app.py"])])
        self.assertEqual(self.store.get_note(self.project, nid)["archived"], 0)  # report only

    def test_a_changed_but_existing_file_is_not_a_dangling_ref(self):
        self.note("uses app.py", files=["app.py"])
        with open(self.file, "w", encoding="utf-8") as f:
            f.write("x = 2\n")
        self.assertEqual(lint.run(self.store, self.project)["dangling"], [])

    def test_an_old_never_used_note_is_flagged_but_pinned_used_or_handoffs_are_not(self):
        cold = self.note("nobody reads this")
        self.age(cold, 120)
        pinned = self.note("kept on purpose", pinned=True)
        self.age(pinned, 120)
        used = self.note("read last week")
        self.age(used, 120)
        with self.store.db:
            self.store.db.execute("UPDATE notes SET use_count=3 WHERE id=?", (used,))
        ho = self.note("old progress report", kind="handoff")
        self.age(ho, 120)
        fresh = self.note("new note")
        found = lint.run(self.store, self.project, days=90)
        self.assertEqual([n["id"] for n in found["unused"]], [cold])
        self.assertGreaterEqual(found["unused"][0]["age_days"], 119)
        self.assertNotIn(fresh, [n["id"] for n in found["unused"]])

    def test_the_days_threshold_is_honoured(self):
        nid = self.note("quiet")
        self.age(nid, 10)
        self.assertEqual(lint.run(self.store, self.project, days=30)["unused"], [])
        self.assertEqual([n["id"] for n in lint.run(self.store, self.project, days=7)["unused"]], [nid])

    def test_contradiction_candidates_come_from_the_digest_detector(self):
        self.note("sync policy", "always run sync after an edit", files=["app.py"])
        self.note("sync warning", "never run sync after an edit", files=["app.py"])
        found = lint.run(self.store, self.project)
        self.assertEqual(len(found["contradictions"]), 1)
        self.assertIn("sync", found["contradictions"][0]["tokens"])

    def test_a_clean_project_reports_no_findings(self):
        self.note("healthy", files=["app.py"])
        found = lint.run(self.store, self.project)
        self.assertEqual((found["dangling"], found["unused"], found["contradictions"]), ([], [], []))
        self.assertIn("no findings", lint.render(found))


class CliTests(Base):
    def run_cli(self, *argv):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["--db", self.db, "lint", *argv, "--path", self.root])
        return code, out.getvalue(), err.getvalue()

    def test_findings_render_and_set_the_exit_code(self):
        nid = self.note("uses app.py", files=["app.py"])
        os.remove(self.file)
        code, out, _ = self.run_cli()
        self.assertEqual(code, 1)
        self.assertIn("citing deleted files (1):", out)
        self.assertIn(f"#{nid}", out)
        self.assertIn("Nothing was changed", out)

    def test_json_output_and_a_clean_exit(self):
        self.note("healthy", files=["app.py"])
        code, out, _ = self.run_cli("--json")
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual((data["checked"], data["dangling"], data["unused"]), (1, [], []))


if __name__ == "__main__":
    unittest.main()
