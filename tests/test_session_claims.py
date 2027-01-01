"""Locks between sessions of one agent.

Two Claude sessions in one checkout share the name "claude@proj". The host's session id is what tells them
apart: in the MCP server's environment, in a hook's input, and in the shell a CLI command runs in.
"""

import contextlib
import io
import os
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from memdex import cli as cli_module
from memdex.cli import main
from memdex.project import resolve
from memdex.store import SCHEMA_VERSION, Store
from memdex.tools import Session, host_session, render_brief

A, B = "aaaaaaaa-1111", "bbbbbbbb-2222"
IDS = ("CLAUDE_CODE_SESSION_ID", "CLAUDE_SESSION_ID", "CODEX_THREAD_ID", "CODEX_SESSION_ID", "DSH_SESSION_ID",
       "DSH_SHELL", "MEMDEX_CONVERSATION_ID", "MEMDEX_AGENT", "MEMDEX_ALLOW_LOCK")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.root = os.path.join(self.tmp, "proj")
        os.makedirs(self.root)
        for name in ("a.py", "b.py"):
            Path(self.root, name).write_text("x = 1\n", encoding="utf-8")
        self.db = os.path.join(self.tmp, "memdex.db")
        clean = {k: v for k, v in os.environ.items() if k not in IDS}
        patcher = mock.patch.dict(os.environ, clean, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.store = Store(self.db)
        self.project = resolve(self.root)

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def env(self, session, name="CLAUDE_CODE_SESSION_ID"):
        return mock.patch.dict(os.environ, {name: session} if session else {})

    def session(self, chat, agent="claude"):
        """A session as its own MCP server sees it: the id is in the server's environment."""
        return _InEnv(self, Session(self.store, agent, cwd=self.root), chat)

    def cli(self, *args, session="", agent="claude"):
        out = io.StringIO()
        with self.env(session), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = main([*args, "--path", self.root, "--agent", agent, "--db", self.db])
        return code, out.getvalue()

    def hook(self, event, payload, agent="claude"):
        with mock.patch.object(cli_module, "_hook_payload", return_value={"cwd": self.root, **payload}), \
                mock.patch.object(cli_module, "_start_auto_backup"):
            return self.cli("hook", event, agent=agent)

    def edit(self, chat, name="a.py", agent="claude"):
        payload = {"tool_name": "Edit", "tool_input": {"file_path": os.path.join(self.root, name)}}
        return self.hook("pre-edit", {**payload, **({"session_id": chat} if chat else {})}, agent)

    def held(self):
        return sorted((c["session"], c["path"]) for c in self.store.active_claims(self.project))


class _InEnv:
    def __init__(self, case, session, chat):
        self.case, self.inner, self.chat = case, session, chat

    def __getattr__(self, name):
        def call(*args, **kwargs):
            with self.case.env(self.chat):
                return getattr(self.inner, name)(*args, **kwargs)
        return call


class SessionLockTests(Base):
    def test_a_second_session_cannot_take_the_lock(self):
        self.assertIn("claimed 1", self.session(A).claim(["a.py"], exclusive=True))
        out = self.session(B).claim(["a.py"], exclusive=True)
        self.assertIn("✗ not claimed", out)
        self.assertIn("claude@proj [session aaaaaaaa]", out)
        self.assertIn("--release --force", out)
        self.assertEqual(self.held(), [(A, "a.py")])

    def test_the_same_session_can_claim_again_and_refresh(self):
        self.session(A).claim(["a.py"], exclusive=True)
        self.assertIn("claimed 1", self.session(A).claim(["a.py"], exclusive=True))
        self.assertIn("refreshed", self.session(A).claim(["a.py"], refresh=True))
        self.assertIn("nothing to refresh", self.session(B).claim(["a.py"], refresh=True))
        self.assertEqual(self.held(), [(A, "a.py")])

    def test_advisory_claims_of_two_sessions_are_both_kept(self):
        self.session(A).claim(["a.py"])
        self.assertIn("overlaps with other agents", self.session(B).claim(["a.py"]))
        self.assertEqual(self.held(), [(A, "a.py"), (B, "a.py")])

    def test_the_edit_hook_tells_sessions_apart(self):
        self.session(A).claim(["a.py"], exclusive=True)
        self.assertEqual(self.edit(A)[0], 0)
        code, out = self.edit(B)
        self.assertEqual(code, 2, out)
        self.assertIn("another session of your agent", out)
        self.assertEqual(self.edit(B, "b.py")[0], 0)

    def test_the_hooks_own_input_beats_an_inherited_id(self):
        self.session(A).claim(["a.py"], exclusive=True)
        payload = {"tool_name": "Edit", "tool_input": {"file_path": os.path.join(self.root, "a.py")},
                   "session_id": B, "cwd": self.root}
        with mock.patch.object(cli_module, "_hook_payload", return_value=payload):
            self.assertEqual(self.cli("hook", "pre-edit", session=A)[0], 2)

    def test_the_stale_read_check_is_only_about_the_sessions_own_lock(self):
        self.session(A).claim(["a.py"], exclusive=True)
        Path(self.root, "a.py").write_text("x = 2\n", encoding="utf-8")
        code, out = self.edit(A)
        self.assertEqual(code, 2)
        self.assertIn("changed since you claimed it", out)

    def test_two_names_of_one_program_in_one_session_share_the_lock(self):
        self.session(A, "claude-code").claim(["a.py"], exclusive=True)
        self.assertEqual(self.edit(A)[0], 0)
        self.assertEqual(self.edit(B)[0], 2)

    def test_the_brief_shows_the_other_sessions_lock_and_not_ones_own(self):
        self.session(A).claim(["a.py"], exclusive=True)
        brief = lambda chat: render_brief(self.store, self.project, "claude@proj", home=self.tmp, session=chat)
        self.assertNotIn("do not edit without asking", brief(A))
        self.assertIn("do not edit without asking: a.py (claude@proj [session aaaaaaaa])", brief(B))

    def test_the_commit_hook_tells_sessions_apart(self):
        self.session(A).claim(["a.py"], exclusive=True)
        with mock.patch.object(cli_module, "_git", return_value="a.py\n"):
            self.assertEqual(self.cli("hook", "pre-commit", session=A)[0], 0)
            self.assertEqual(self.cli("hook", "pre-commit", session=B)[0], 1)


class ReleaseTests(Base):
    def setUp(self):
        super().setUp()
        self.session(A).claim(["a.py"], exclusive=True)
        self.session(B).claim(["b.py"], exclusive=True)

    def test_a_handoff_releases_only_its_own_session(self):
        self.assertIn("Released 1 claim", self.session(B).handoff("done", "next"))
        self.assertEqual(self.held(), [(A, "a.py")])

    def test_release_is_the_sessions_own_unless_forced(self):
        self.assertIn("released 0", self.cli("claim", "a.py", "--release", session=B)[1])
        self.assertEqual(len(self.held()), 2)
        self.assertIn("released 1", self.cli("claim", "a.py", "--release", "--force", session=B)[1])
        self.assertEqual(self.held(), [(B, "b.py")])

    def test_a_shell_without_an_id_can_still_drop_an_agents_locks(self):
        self.assertIn("released 2", self.cli("claim", "--release")[1])

    def test_the_end_of_a_session_releases_its_locks(self):
        code, out = self.hook("session-end", {"session_id": A, "hook_event_name": "SessionEnd"})
        self.assertEqual(code, 0, out)
        self.assertEqual(self.held(), [(B, "b.py")])

    def test_a_compaction_keeps_the_locks(self):
        self.hook("session-end", {"session_id": A, "hook_event_name": "PreCompact"})
        self.assertEqual(len(self.held()), 2)


class UnknownSessionTests(Base):
    def test_without_ids_the_agent_name_decides_as_before(self):
        self.session("").claim(["a.py"], exclusive=True)
        self.assertEqual(self.edit(B)[0], 0)
        self.assertEqual(self.edit(B, agent="codex")[0], 2)
        self.assertIn("claimed 1", self.session(B).claim(["a.py"], exclusive=True))
        self.assertEqual(self.held(), [(B, "a.py")])  # taken over, not listed twice

    def test_only_the_agents_own_host_is_believed(self):
        with self.env(A):
            self.assertEqual(host_session("claude@proj"), A)
            self.assertEqual(host_session("codex@proj"), "")
        with self.env(B, "CODEX_THREAD_ID"):
            self.assertEqual(host_session("codex"), B)

    def test_a_per_call_id_beats_the_servers_environment(self):
        s = Session(self.store, "claude", cwd=self.root, conversation_id=B)
        with self.env(A):
            self.assertEqual(s.claim_session, B)


class MigrationTests(Base):
    def test_live_claims_survive_and_the_key_gains_the_session(self):
        self.store.close()
        con = sqlite3.connect(self.db)
        con.executescript(
            "DROP TABLE claims; CREATE TABLE claims(project TEXT, agent TEXT, path TEXT, intent TEXT, "
            "created_at REAL, expires_at REAL, exclusive INTEGER DEFAULT 0, token INTEGER DEFAULT 0, sha TEXT, "
            "PRIMARY KEY(project, agent, path)); PRAGMA user_version=17;")
        con.execute("INSERT INTO claims VALUES(?,?,?,?,?,?,?,?,?)",
                    (self.project.key, "claude@proj", "a.py", "old", 1.0, 9e9, 1, 7, None))
        con.commit()
        con.close()
        self.store = Store(self.db)
        self.assertEqual(self.store.schema_version, SCHEMA_VERSION)
        row = self.store.active_claims(self.project)[0]
        self.assertEqual((row["session"], row["intent"], row["token"], row["exclusive"]), ("", "old", 7, 1))
        self.assertEqual(self.edit(B, agent="codex")[0], 2)
        key = [r[1] for r in self.store.db.execute("PRAGMA table_info(claims)") if r[5]]
        self.assertEqual(sorted(key), ["agent", "path", "project", "session"])
        self.assertIsNone(self.store.db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='claims_v17'").fetchone())


if __name__ == "__main__":
    unittest.main()


class ReleaseByPathTests(Base):
    def test_a_lock_is_released_by_the_path_it_was_taken_with(self):
        # A claim is stored project-relative. Release compared the argument as typed, so a lock taken
        # with an absolute path (what MCP clients usually send) answered "released 0" and stayed for
        # its full two hours.
        session = Session(self.store, agent_name="claude")
        session.cwd = self.root
        for typed in (os.path.join(self.root, "a.py"), "./a.py", os.path.join(".", "a.py")):
            self.assertIn("claimed 1", session.claim(paths=[typed], intent="edit", exclusive=True))
            self.assertEqual(session.claim(paths=[typed], release=True), "released 1 claim(s).")
            self.assertEqual(self.store.active_claims(self.project), [])
        session.claim(paths=["."], intent="all", exclusive=True)
        self.assertEqual(session.claim(paths=["."], release=True), "released 1 claim(s).")

    def test_a_claim_that_would_already_be_over_is_refused_not_reported_as_held(self):
        # minutes=0 (or less) stored a lease that had run out and answered "claimed ... exclusive": the
        # caller believed it held a lock that refused nobody.
        session = Session(self.store, agent_name="claude")
        session.cwd = self.root
        for minutes in (0, -5, "0"):
            out = session.claim(paths=["a.py"], intent="edit", exclusive=True, minutes=minutes)
            self.assertIn("not claimed", out)
            self.assertEqual(self.store.active_claims(self.project), [])
        self.assertIn("claimed 1", session.claim(paths=["a.py"], intent="edit", exclusive=True, minutes=1))
        self.assertEqual(len(self.store.active_claims(self.project)), 1)


class SupersedeReportTests(Base):
    def test_replacing_a_number_that_is_not_a_note_here_is_not_reported_as_a_replacement(self):
        session = Session(self.store, agent_name="claude")
        session.cwd = self.root
        first = self.store.add_note(self.project, "note", "first", "body", "claude")
        missing = session.remember("note", "second", "something else entirely", supersedes=999)
        self.assertNotIn("replaces #999", missing)
        self.assertIn("nothing was replaced", missing)
        # a machine-wide tool note cannot replace a project note: both stay current
        tool = session.remember("tool", "ego-browser: opens slowly", "wait for it", supersedes=first)
        self.assertIn("nothing was replaced", tool)
        self.assertIsNone(self.store.get_note(self.project, first)["superseded_by"])
        real = session.remember("note", "third", "a different subject altogether", supersedes=first)
        self.assertIn(f"replaces #{first}", real)
        self.assertNotIn("nothing was replaced", real)

