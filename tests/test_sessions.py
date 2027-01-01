"""Session liveness and `wake`: if an agent has work waiting but no live session, open one.

A brief is the heartbeat (`render_brief` touches the sessions table), so any agent that works normally
registers itself with zero ceremony. `wake` is the other half: it opens a new session only when two
conditions hold — something is waiting (an unread message or someone else's handoff) and no session of
that agent is live.
"""

import contextlib
import io
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from memdex import project as projects
from memdex.cli import main
from memdex.store import Store
from memdex.tools import Session


class Base(unittest.TestCase):
    def setUp(self):
        # These fixtures simulate named legacy agents inside a single runner process.
        for key in ("CODEX_THREAD_ID", "DSH_SESSION_ID", "MEMDEX_CONVERSATION_ID", "DSH_SHELL"):
            original = os.environ.pop(key, None)
            if original is not None:
                self.addCleanup(os.environ.__setitem__, key, original)
        self.tmp = tempfile.mkdtemp()
        self.root = os.path.join(self.tmp, "proj")
        os.makedirs(os.path.join(self.root, "src"))
        Path(self.root, "src", "app.py").write_text("x = 1\n", encoding="utf-8")
        self.db = os.path.join(self.tmp, "memdex.db")
        self.store = Store(self.db)
        self.project = projects.resolve(self.root)
        self.saved_agent = os.environ.get("MEMDEX_AGENT")
        os.environ.pop("MEMDEX_AGENT", None)

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.tmp, ignore_errors=True)
        if self.saved_agent is None:
            os.environ.pop("MEMDEX_AGENT", None)
        else:
            os.environ["MEMDEX_AGENT"] = self.saved_agent

    def cli(self, agent, *args):
        buf = io.StringIO()
        saved = os.environ.get("MEMDEX_AGENT")
        os.environ["MEMDEX_AGENT"] = agent
        try:
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
                try:
                    code = main([*args, "--path", self.root, "--db", self.db])
                except SystemExit as e:
                    code = e.code
        finally:
            if saved is None:
                os.environ.pop("MEMDEX_AGENT", None)
            else:
                os.environ["MEMDEX_AGENT"] = saved
        return code, buf.getvalue()


class LivenessTests(Base):
    def test_a_brief_registers_the_session(self):
        self.cli("claude", "brief")
        live = self.store.live_sessions(self.project)
        self.assertEqual([row["agent"] for row in live], ["claude@proj"])

    def test_sessions_expire_after_the_ttl(self):
        self.store.touch_session(self.project, "claude@proj")
        self.store.db.execute("UPDATE sessions SET last_seen_at = last_seen_at - 700")
        self.store.db.commit()
        self.assertEqual(self.store.live_sessions(self.project), [])

    def test_ping_and_close(self):
        code, out = self.cli("codex", "session", "ping")
        self.assertIn("pinged codex@proj", out)
        code, out = self.cli("codex", "session", "list")
        self.assertIn("codex@proj", out)
        code, out = self.cli("codex", "session", "close")
        self.assertIn("closed codex", out)
        self.assertEqual(self.store.live_sessions(self.project), [])


class WakeTests(Base):
    def test_nothing_waiting_opens_nothing(self):
        code, out = self.cli("claude", "wake", "--command", "python -c pass")
        self.assertIn("nothing is waiting", out)

    def test_a_live_session_is_left_alone(self):
        self.cli("claude", "brief")  # heartbeat
        self.store.post(self.project, "codex@proj", "for you", "claude")
        code, out = self.cli("claude", "wake", "--command", "python -c pass")
        self.assertIn("already has a live session", out)

    def test_waiting_work_launches_the_command_for_a_dead_session(self):
        self.store.post(self.project, "codex@proj", "the build is red", "claude")
        marker = os.path.join(self.tmp, "woke.txt")
        cmd = f"python -c \"open(r'{marker}', 'w').write('woke')\""
        code, out = self.cli("claude", "wake", "--command", cmd)
        self.assertIn("has no live session", out)
        self.assertEqual(code, 0)
        self.assertTrue(os.path.isfile(marker))
        self.assertEqual(Path(marker).read_text(), "woke")

    @unittest.skipUnless(os.name == "nt", "how Windows starts a program")
    def test_on_windows_a_plain_path_and_a_cmd_shim_can_be_started(self):
        # POSIX splitting ate the backslashes of an unquoted path, and CreateProcess does not find the
        # .cmd shims npm installs (claude.cmd, codex.cmd) by bare name: "could not start", exit 2.
        import sys
        self.store.post(self.project, "codex@proj", "the build is red", "claude")
        marker = os.path.join(self.tmp, "woke.txt")
        code, out = self.cli("claude", "wake", "--command",
                             f"{sys.executable} -c \"open(r'{marker}', 'w').write('path')\"")
        self.assertEqual((code, Path(marker).read_text()), (0, "path"), out)
        shims = os.path.join(self.tmp, "shims")
        os.makedirs(shims)
        Path(shims, "fakeagent9.cmd").write_text("@echo off\r\necho %2> \"%~dp0said.txt\"\r\n", encoding="ascii")
        with mock.patch.dict(os.environ, {"PATH": shims + os.pathsep + os.environ.get("PATH", "")}):
            code, out = self.cli("claude", "wake", "--command", "fakeagent9 -p 'brief'")
        self.assertEqual(code, 0, out)
        self.assertEqual(Path(shims, "said.txt").read_text().strip(), "brief")

    def test_a_handoff_from_someone_else_is_waiting_work(self):
        self.cli("codex", "handoff", "done", "--next", "wire timeout")
        code, out = self.cli("claude", "wake")
        self.assertIn("handoff #1 from codex@proj", out)
        self.assertIn("pass --command", out)

    def test_dry_run_prints_without_running(self):
        self.store.post(self.project, "codex@proj", "hi", "claude")
        marker = os.path.join(self.tmp, "must-not-exist.txt")
        code, out = self.cli("claude", "wake", "--command",
                             f"python -c \"open(r'{marker}', 'w')\"", "--dry-run")
        self.assertIn("would run:", out)
        self.assertFalse(os.path.exists(marker))


class RenameTests(Base):
    def test_rename_moves_live_state_and_remembers_the_alias(self):
        self.store.post(self.project, "claude@proj", "for you", "codex")
        self.store.touch_session(self.project, "codex@proj")
        self.store.claim(self.project, "codex@proj", ["src/app.py"], "editing")
        self.store.prepare_inbox_batch(self.project, "codex@proj", 60)
        self.cli("codex", "inbox")  # cursor exists for the old name

        counts = self.store.rename_agent("codex", "gpt")
        self.assertEqual(counts["messages"], 1)
        self.assertGreaterEqual(counts["cursors"], 1)
        self.assertEqual(counts["inbox_delivery"], 1)
        self.assertGreaterEqual(counts["claims"], 1)

        # A sender who still posts to the old name: the alias resolves it for them.
        claude = Session(self.store, agent_name="claude")
        claude.cwd = self.root
        out = claude.post("second", to="codex")
        self.assertIn("renamed itself gpt", out)
        got = Session(self.store, agent_name="gpt")
        got.cwd = self.root
        self.assertIn("second", got.inbox())

    def test_post_to_an_old_name_lands_on_the_new_one(self):
        self.store.rename_agent("codex", "gpt")
        s = Session(self.store, agent_name="claude")
        s.cwd = self.root
        out = s.post("hi", to="codex")
        self.assertIn("posted", out)
        self.assertIn("renamed itself gpt", out)
        got = self.store.db.execute("SELECT recipient FROM messages").fetchone()[0]
        self.assertEqual(got, "gpt")

    def test_a_rename_chain_resolves_to_the_end(self):
        self.store.rename_agent("codex", "gpt")
        self.store.rename_agent("gpt", "o3")
        self.assertEqual(self.store.canonical_agent("codex"), "o3")
        self.assertEqual(self.store.canonical_agent("codex@proj"), "o3@proj")
        self.assertIsNone(self.store.canonical_agent("deepseek"))

    def test_reverse_rename_does_not_leave_an_alias_cycle(self):
        self.store.rename_agent("codex", "gpt")
        self.store.rename_agent("gpt", "codex")
        self.assertIsNone(self.store.canonical_agent("codex"))
        self.assertEqual(self.store.canonical_agent("gpt"), "codex")

    def test_rename_updates_task_owners_and_matches_literal_agent_names(self):
        self.store.post(self.project, "claude@proj", "for you", "bot_%")
        task_id = self.store.create_task(self.project, "claude", "Owned task", "Still assigned", owner="bot_%")
        self.store.claim(self.project, "bot_%@proj", ["src/app.py"], "editing")

        counts = self.store.rename_agent("bot_%", "reviewer")

        self.assertEqual(counts["messages"], 1)
        self.assertEqual(counts["tasks"], 1)
        self.assertEqual(self.store.canonical_agent("bot_%@proj"), "reviewer@proj")
        task = self.store.db.execute("SELECT owner FROM tasks WHERE id=?", (task_id,)).fetchone()
        self.assertEqual(task["owner"], "reviewer")
        claim = self.store.db.execute("SELECT agent FROM claims WHERE project=?", (self.project.key,)).fetchone()
        self.assertEqual(claim["agent"], "reviewer@proj")

    def test_rename_collision_rolls_back_and_cli_reports_it(self):
        self.store.touch_session(self.project, "codex@proj")
        self.store.touch_session(self.project, "gpt@proj")
        self.store.claim(self.project, "codex@proj", ["src/app.py"], "old")
        self.store.claim(self.project, "gpt@proj", ["src/app.py"], "new")

        code, out = self.cli("codex", "session", "rename", "--rename-from", "codex", "--rename-to", "gpt")

        self.assertEqual(code, 2)
        self.assertIn("rename refused", out)
        self.assertEqual(self.store.canonical_agent("codex"), None)
        agents = {r["agent"] for r in self.store.live_sessions(self.project)}
        self.assertEqual(agents, {"codex@proj", "gpt@proj"})


class SubAddressTests(Base):
    def test_broadcast_reaches_a_sub_addressed_session(self):
        self.store.post(self.project, "claude@proj", "all hands", "deepseek")
        sub = Session(self.store, agent_name="deepseek/resume")
        sub.cwd = self.root
        out = sub.inbox()
        self.assertIn("all hands", out)
        # The sub-session's cursor is its own; the base name's cursor is untouched.
        self.assertIsNone(self.store.db.execute(
            "SELECT last_id FROM cursors WHERE agent='deepseek@proj'").fetchone())

    def test_sub_addressed_mail_does_not_leak_to_the_base_session(self):
        self.store.post(self.project, "claude@proj", "private to resume", "deepseek/resume")
        base = Session(self.store, agent_name="deepseek")
        base.cwd = self.root
        self.assertEqual(base.inbox(), "no unread messages.")
        sub = Session(self.store, agent_name="deepseek/resume")
        sub.cwd = self.root
        self.assertIn("private to resume", sub.inbox())

    def test_whoami_warns_when_a_sibling_session_shares_the_name(self):
        self.store.touch_session(self.project, "deepseek/resume@proj")
        code, out = self.cli("deepseek", "whoami")
        self.assertIn("careful", out)
        self.assertIn("deepseek/resume@proj", out)

    def test_backup_snapshot_is_consistent_and_readable(self):
        import sqlite3
        self.cli("deepseek", "brief")
        out_dir = os.path.join(self.tmp, "baks")
        code, out = self.cli("deepseek", "backup", "--to", out_dir)
        self.assertEqual(code, 0)
        self.assertIn("backup:", out)
        files = [f for f in os.listdir(out_dir) if f.endswith(".db")]
        self.assertEqual(len(files), 1)
        con = sqlite3.connect(f"file:{os.path.join(out_dir, files[0])}?mode=ro", uri=True)
        try:
            self.assertEqual(con.execute("PRAGMA user_version").fetchone()[0],
                             self.store.schema_version)
            self.assertEqual(con.execute("SELECT count(*) FROM notes").fetchone()[0],
                             self.store.db.execute("SELECT count(*) FROM notes").fetchone()[0])
        finally:
            con.close()

    def test_model_tier_scales_the_brief_budget(self):
        from memdex.tools import tier_budget, tier_scale
        saved = os.environ.get("MEMDEX_MODEL_TIER")
        try:
            os.environ["MEMDEX_MODEL_TIER"] = "premium"
            self.assertEqual(tier_budget(1000), 700)
            self.assertEqual(tier_scale(), 0.7)
            os.environ["MEMDEX_MODEL_TIER"] = "cheap"
            self.assertEqual(tier_budget(1000), 1600)
            self.assertEqual(tier_scale(), 1.6)
            os.environ["MEMDEX_MODEL_TIER"] = "weird"
            self.assertEqual(tier_budget(1000), 1000)
            self.assertEqual(tier_scale(), 1.0)
        finally:
            if saved is None:
                os.environ.pop("MEMDEX_MODEL_TIER", None)
            else:
                os.environ["MEMDEX_MODEL_TIER"] = saved

    def test_premium_tier_trims_summaries_shorter(self):
        saved = os.environ.get("MEMDEX_MODEL_TIER")
        try:
            os.environ["MEMDEX_MODEL_TIER"] = "premium"
            s = Session(self.store, agent_name="deepseek")
            s.cwd = self.root
            self.cli("deepseek", "index")
            out = s.file_summary_save("src/app.py", "x" * 3500)
            self.assertIn("trimmed from 3,500 chars to 2,800", out)
        finally:
            if saved is None:
                os.environ.pop("MEMDEX_MODEL_TIER", None)
            else:
                os.environ["MEMDEX_MODEL_TIER"] = saved

    def test_bench_prints_savings_at_a_price(self):
        self.cli("deepseek", "brief")  # index first
        code, out = self.cli("deepseek", "bench", "--price-per-mtok", "15")
        self.assertEqual(code, 0)
        self.assertIn("saved per avoided", out)


if __name__ == "__main__":
    unittest.main()
