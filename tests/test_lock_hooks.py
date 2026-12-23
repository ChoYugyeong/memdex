"""The lock check before a shell command, and before an edit in Codex and Gemini CLI.

Each host sends its tool call as JSON on stdin and takes exit 2 as "blocked" (stderr goes to the model).
The payload shapes here are the ones the hosts document: Claude Code `Bash`/`PowerShell`/`NotebookEdit`,
Codex `Bash` and `apply_patch` (the patch text in `tool_input.command`), Gemini CLI `write_file`,
`replace` and `run_shell_command`.
"""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from memdex import prehook
from memdex.cli import main
from memdex.project import resolve
from memdex.shellwrites import patch_paths, writes

REPO = str(Path(__file__).resolve().parents[1])
IDS = ("CLAUDE_CODE_SESSION_ID", "CLAUDE_SESSION_ID", "CODEX_THREAD_ID", "CODEX_SESSION_ID", "DSH_SESSION_ID",
       "DSH_SHELL", "MEMDEX_CONVERSATION_ID", "MEMDEX_AGENT", "MEMDEX_ALLOW_LOCK", "MEMDEX_PROJECT",
       "GIT_DIR", "GIT_WORK_TREE", "CODEX_HOME")


def norm(paths):
    return [p.replace("\\", "/") for p in paths]


class ShellWritesTests(unittest.TestCase):
    WRITES = {
        "echo x > a.py": ["a.py"],
        "echo x >> 'my file.py'": ["my file.py"],
        "cat a.py 2> err.log": ["err.log"],
        "cat > src/store.py <<'EOF'\nrm other.py\nEOF": ["src/store.py"],
        "sed -i 's/a/b/' src/store.py": ["src/store.py"],
        "sed -i.bak -e 's/a/b/' a.py b.py": ["a.py", "b.py"],
        "perl -pi -e 's/a/b/' f.txt": ["f.txt"],
        "mv a.py b.py": ["a.py", "b.py"],
        "cp a.py b.py": ["b.py"],
        "cp a.py src/": ["src/a.py"],
        "rm -rf src": ["src"],
        "rm src/*.py": ["src/*.py"],
        "FOO=1 sudo rm x.py": ["x.py"],
        "tee -a log.txt < in.txt": ["log.txt"],
        "dd if=/dev/zero of=a.bin": ["a.bin"],
        "curl -s https://example.com -o a.html": ["a.html"],
        "cd src && rm store.py": ["src/store.py"],
        "bash -lc \"echo hi >> 'src/store.py'\"": ["src/store.py"],
        "git checkout -- src/store.py": ["src/store.py"],
        "git checkout .": ["."],
        "git restore a.py": ["a.py"],
        "git -C sub rm x.py": ["sub/x.py"],
        "git stash push -- a.py": ["a.py"],
        "prettier --write src/a.ts": ["src/a.ts"],
        "black src": ["src"],
        # PowerShell and cmd
        'Set-Content -Path src\\store.py -Value "hi"': ["src/store.py"],
        '"x" | Out-File src/store.py -Encoding utf8': ["src/store.py"],
        "Get-Content a.py | Out-File -FilePath out.txt": ["out.txt"],
        "Remove-Item src\\store.py -Force": ["src/store.py"],
        "Copy-Item a.py -Destination b.py": ["b.py"],
        "Move-Item a.py b.py": ["a.py", "b.py"],
        "[IO.File]::WriteAllText('src/store.py', 'x')": ["src/store.py"],
        'powershell -NoProfile -Command "Remove-Item src\\store.py -Force"': ["src/store.py"],
        "cmd /c del src\\store.py": ["src/store.py"],
        "$x = @'\nrm a.py\n'@\n$x > b.txt": ["b.txt"],
    }
    READS = [
        "cat a.py", "grep -i foo a.py | head", "cat a.py > /dev/null 2>&1", "ls 2>$null",
        "sed -n 1,5p src/store.py", "git diff src/store.py", "git status", "git checkout main",
        "git stash list", "git clean -n", "git rm --cached a.py", "git log -- a.py",
        "prettier --check src/a.ts", "black --check src", "python fix.py src/store.py",
        "echo \"a > b\" ; echo 'rm x'", "Get-Content src\\store.py", "cd $X; rm store.py",
        "rm $f", "wc -l < a.py", "diff a.py b.py", "memdex claim src/store.py --exclusive --force",
        "python -m unittest tests.test_store 2>&1 | tail -5",
    ]
    TREE = {"git stash": "git stash", "git stash -u": "git stash", "git reset --hard HEAD~1": "git reset --hard",
            "git clean -fdx": "git clean"}

    def test_write_commands(self):
        for command, expected in self.WRITES.items():
            with self.subTest(command=command):
                self.assertEqual(norm(writes(command, REPO).paths), expected)

    def test_read_commands_write_nothing(self):
        for command in self.READS:
            with self.subTest(command=command):
                found = writes(command, REPO)
                self.assertEqual((found.paths, found.tree), ([], []))

    def test_commands_that_rewrite_the_tree(self):
        for command, expected in self.TREE.items():
            with self.subTest(command=command):
                self.assertEqual(writes(command, REPO).tree, [expected])

    def test_argv_list(self):
        self.assertEqual(writes(["bash", "-lc", "rm a.py && echo 'x' > b.py"]).paths, ["a.py", "b.py"])
        self.assertEqual(writes(["rm", "a.py"]).paths, ["a.py"])

    def test_copy_into_a_directory_names_the_new_file(self):
        self.assertEqual(norm(writes("cp README.md memdex", REPO).paths), ["memdex/README.md"])

    def test_patch_paths(self):
        patch = ("*** Begin Patch\n*** Update File: src/a.py\n*** Move to: src/b.py\n@@\n-x\n+y\n"
                 "*** Add File: c.py\n+z\n*** Delete File: d.py\n*** End Patch\n")
        self.assertEqual(patch_paths(patch), ["src/a.py", "src/b.py", "c.py", "d.py"])
        self.assertEqual(writes("apply_patch <<'EOF'\n" + patch + "EOF").paths,
                         ["src/a.py", "src/b.py", "c.py", "d.py"])


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.root = os.path.join(self.tmp, "proj")
        os.makedirs(os.path.join(self.root, "src"))
        for name in ("store.py", "api.py"):
            Path(self.root, "src", name).write_text("VALUE = 1\n", encoding="utf-8")
        self.db = os.path.join(self.tmp, "memdex.db")
        clean = {k: v for k, v in os.environ.items() if k not in IDS}
        patcher = mock.patch.dict(os.environ, clean, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.env = dict(clean, MEMDEX_HOME=self.tmp,
                        PYTHONPATH=os.pathsep.join(x for x in (REPO, clean.get("PYTHONPATH")) if x))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def cli(self, *args, agent="claude", session=""):
        buf = io.StringIO()
        with mock.patch.dict(os.environ, {"MEMDEX_CONVERSATION_ID": session} if session else {}), \
                contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            code = main([*args, "--path", self.root, "--agent", agent, "--db", self.db])
        return code, buf.getvalue()

    def lock(self, path="src/store.py", agent="claude", session=""):
        code, out = self.cli("claim", path, "--exclusive", "--intent", "refactor", agent=agent, session=session)
        self.assertEqual(code, 0, out)

    def hook(self, payload, agent="codex", path=True, cwd=None):
        """The hook as a host starts it: a new process, the call on stdin."""
        argv = [sys.executable, "-m", "memdex", "hook", "pre-edit", "--agent", agent, "--db", self.db]
        proc = subprocess.run(argv + (["--path", self.root] if path else []), input=json.dumps(payload),
                              capture_output=True, text=True, encoding="utf-8", env=self.env, timeout=60,
                              cwd=cwd or self.root)
        return proc.returncode, proc.stdout, proc.stderr

    def shell(self, command, tool="Bash", **more):
        return {"tool_name": tool, "tool_input": {"command": command}, "cwd": self.root, **more}


class ShellHookTests(Base):
    def test_common_writes_to_a_locked_file_are_blocked(self):
        self.lock()
        for command in ("echo x > src/store.py", "sed -i 's/1/2/' src/store.py", "mv src/store.py src/old.py",
                        "rm -rf src", "rm src/*.py", "git checkout -- src/store.py", "cd src && rm store.py",
                        "cp src/api.py src/store.py", "tee src/store.py < src/api.py"):
            with self.subTest(command=command):
                rc, out, err = self.hook(self.shell(command))
                self.assertEqual(rc, 2, out + err)
                self.assertIn("blocked: locked by claude@", err)
                self.assertIn("this command writes", err)
                self.assertEqual(out, "")  # Gemini CLI reads stdout before stderr

    def test_powershell_writes_are_blocked(self):
        self.lock()
        for command in ('Set-Content -Path src\\store.py -Value "x"', '"x" | Out-File src/store.py',
                        "Remove-Item src\\store.py", "[IO.File]::WriteAllText('src/store.py', 'x')"):
            with self.subTest(command=command):
                rc, out, err = self.hook(self.shell(command, tool="PowerShell"))
                self.assertEqual(rc, 2, out + err)

    def test_reading_a_locked_file_is_allowed(self):
        self.lock()
        for command in ("cat src/store.py", "grep VALUE src/store.py | head -3", "git diff src/store.py",
                        "sed -n 1,3p src/store.py", "Get-Content src\\store.py", "python -m unittest 2>&1 | tail",
                        "cat src/store.py > /dev/null"):
            with self.subTest(command=command):
                rc, out, err = self.hook(self.shell(command))
                self.assertEqual(rc, 0, out + err)

    def test_writing_another_file_is_allowed(self):
        self.lock()
        for command in ("echo x > src/api.py", "rm src/api.py", "echo x > ../outside.txt"):
            with self.subTest(command=command):
                rc, out, err = self.hook(self.shell(command))
                self.assertEqual(rc, 0, out + err)

    def test_own_lock_does_not_block_the_shell(self):
        self.lock(agent="codex")
        rc, out, err = self.hook(self.shell("echo x > src/store.py"), agent="codex")
        self.assertEqual(rc, 0, out + err)

    def test_sessions_of_one_agent_block_each_other(self):
        self.lock(agent="claude", session="chat-a")
        payload = self.shell("echo x > src/store.py")
        rc, out, err = self.hook(dict(payload, session_id="chat-b"), agent="claude")
        self.assertEqual(rc, 2, out + err)
        self.assertIn("another session of your agent", err)
        rc, out, err = self.hook(dict(payload, session_id="chat-a"), agent="claude")
        self.assertEqual(rc, 0, out + err)

    def test_relative_path_follows_the_commands_directory(self):
        self.lock()
        payload = self.shell("echo x > store.py")
        payload["cwd"] = os.path.join(self.root, "src")
        self.assertEqual(self.hook(payload)[0], 2)
        payload["cwd"] = self.root
        self.assertEqual(self.hook(payload)[0], 0)

    def test_advisory_claim_only_notes(self):
        self.cli("claim", "src/store.py", "--intent", "review")
        rc, out, err = self.hook(self.shell("echo x > src/store.py"))
        self.assertEqual(rc, 0, err)
        self.assertIn("advisory", err)
        self.assertEqual(out, "")

    def test_allow_lock_env_bypasses(self):
        self.lock()
        self.env["MEMDEX_ALLOW_LOCK"] = "1"
        rc, _, err = self.hook(self.shell("rm src/store.py"))
        self.assertEqual(rc, 0, err)

    def test_whole_project_lock_blocks_any_write_inside(self):
        self.lock(path=".")
        self.assertEqual(self.hook(self.shell("echo x > notes.txt"))[0], 2)
        self.assertEqual(self.hook(self.shell("cat src/api.py"))[0], 0)


class GitTreeTests(Base):
    def setUp(self):
        super().setUp()
        for args in (["init", "-q"], ["add", "."],
                     ["-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "init"]):
            subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True)
        self.lock()

    def test_stash_and_hard_reset_are_blocked_while_the_locked_file_has_changes(self):
        Path(self.root, "src", "store.py").write_text("VALUE = 2\n", encoding="utf-8")
        for command in ("git stash", "git reset --hard", "git checkout ."):
            with self.subTest(command=command):
                rc, out, err = self.hook(self.shell(command))
                self.assertEqual(rc, 2, out + err)
                self.assertIn("src/store.py", err)

    def test_stash_is_allowed_when_the_locked_file_is_unchanged(self):
        Path(self.root, "src", "api.py").write_text("VALUE = 3\n", encoding="utf-8")
        for command in ("git stash", "git reset --hard"):
            with self.subTest(command=command):
                rc, out, err = self.hook(self.shell(command))
                self.assertEqual(rc, 0, out + err)


class CodexHookTests(Base):
    PATCH = ("*** Begin Patch\n*** Update File: src/api.py\n@@\n-VALUE = 1\n+VALUE = 2\n"
             "*** Update File: src/store.py\n@@\n-VALUE = 1\n+VALUE = 3\n*** End Patch\n")

    def payload(self, tool, command):
        return {"session_id": "s1", "turn_id": "t1", "transcript_path": None, "cwd": self.root,
                "hook_event_name": "PreToolUse", "model": "gpt", "permission_mode": "default",
                "tool_name": tool, "tool_input": {"command": command}, "tool_use_id": "u1"}

    def test_patch_touching_a_locked_file_is_blocked(self):
        self.lock()
        rc, out, err = self.hook(self.payload("apply_patch", self.PATCH))
        self.assertEqual(rc, 2, out + err)
        self.assertIn("blocked: locked by claude@", err)

    def test_patch_on_other_files_is_allowed(self):
        self.lock(path="src/other.py")
        rc, out, err = self.hook(self.payload("apply_patch", self.PATCH))
        self.assertEqual(rc, 0, out + err)

    def test_patch_passed_through_the_shell_is_blocked(self):
        self.lock()
        rc, out, err = self.hook(self.payload("Bash", "apply_patch <<'EOF'\n" + self.PATCH + "EOF"))
        self.assertEqual(rc, 2, out + err)

    def test_shell_write_is_blocked_and_read_is_not(self):
        self.lock()
        self.assertEqual(self.hook(self.payload("Bash", "echo x > src/store.py"))[0], 2)
        self.assertEqual(self.hook(self.payload("Bash", "cat src/store.py"))[0], 0)

    def test_own_session_lock_is_not_blocked(self):
        self.lock(agent="codex", session="s1")
        rc, out, err = self.hook(self.payload("apply_patch", self.PATCH))
        self.assertEqual(rc, 0, out + err)
        other = dict(self.payload("apply_patch", self.PATCH), session_id="s2")
        self.assertEqual(self.hook(other)[0], 2)


class GeminiHookTests(Base):
    def payload(self, tool, **tool_input):
        return {"session_id": "g1", "transcript_path": "", "cwd": self.root, "hook_event_name": "BeforeTool",
                "timestamp": "2026-12-23T00:00:00.000Z", "tool_name": tool, "tool_input": tool_input}

    def hook(self, payload, agent="gemini", **kw):
        return super().hook(payload, agent=agent, **kw)

    def test_write_file_and_replace_are_blocked(self):
        self.lock()
        for payload in (self.payload("write_file", file_path="src/store.py", content="x"),
                        self.payload("replace", file_path=os.path.join(self.root, "src", "store.py"),
                                     old_string="1", new_string="2")):
            with self.subTest(tool=payload["tool_name"]):
                rc, out, err = self.hook(payload)
                self.assertEqual(rc, 2, out + err)
                self.assertEqual(out, "")
                self.assertIn("blocked: locked by claude@", err)

    def test_shell_command_with_dir_path(self):
        self.lock()
        rc, out, err = self.hook(self.payload("run_shell_command", command="echo x > store.py", dir_path="src"))
        self.assertEqual(rc, 2, out + err)
        rc, out, err = self.hook(self.payload("run_shell_command", command="type store.py", dir_path="src"))
        self.assertEqual(rc, 0, out + err)

    def test_other_files_and_tools_pass(self):
        self.lock()
        self.assertEqual(self.hook(self.payload("write_file", file_path="src/api.py", content="x"))[0], 0)
        self.assertEqual(self.hook(self.payload("read_file", file_path="src/store.py"))[0], 0)

    def test_own_lock_passes(self):
        self.lock(agent="gemini")
        self.assertEqual(self.hook(self.payload("write_file", file_path="src/store.py", content="x"))[0], 0)


class ClaudeToolTests(Base):
    def test_notebook_edit_uses_notebook_path(self):
        Path(self.root, "nb.ipynb").write_text("{}", encoding="utf-8")
        self.lock(path="nb.ipynb", agent="codex")
        payload = {"tool_name": "NotebookEdit", "cwd": self.root,
                   "tool_input": {"notebook_path": os.path.join(self.root, "nb.ipynb"), "new_source": "x"}}
        rc, out, err = self.hook(payload, agent="claude")
        self.assertEqual(rc, 2, out + err)


class QuickExitTests(Base):
    """`prehook.quick` answers without the CLI when no claim can apply; it must never answer wrongly."""

    def quick(self, payload, *argv):
        with mock.patch.object(prehook, "read_payload", return_value=payload), \
                mock.patch.dict(os.environ, {"MEMDEX_HOME": self.tmp}):
            try:
                return prehook.quick(list(argv))
            finally:
                prehook.PAYLOAD = None

    def test_no_claims_anywhere_is_an_immediate_pass(self):
        self.cli("whoami")  # creates the database
        self.assertEqual(self.quick(self.shell("rm src/store.py"), "--db", self.db), 0)

    def test_a_claim_in_this_project_needs_the_full_check(self):
        self.lock()
        self.assertIsNone(self.quick(self.shell("rm src/store.py"), "--db", self.db))
        self.assertIsNone(self.quick(self.shell("rm src/store.py"), "--db", self.db, "--path", self.root))

    def test_a_read_only_command_passes_even_with_claims(self):
        self.lock()
        self.assertEqual(self.quick(self.shell("cat src/store.py"), "--db", self.db), 0)

    def test_a_claim_in_another_project_does_not_slow_this_one(self):
        self.lock()
        other = os.path.join(self.tmp, "other")
        os.makedirs(other)
        payload = dict(self.shell("rm a.py"), cwd=other)
        self.assertEqual(self.quick(payload, "--db", self.db), 0)

    def test_tools_that_do_not_write_pass(self):
        self.lock()
        self.assertEqual(self.quick({"tool_name": "Read", "tool_input": {"file_path": "src/store.py"}}), 0)

    def test_missing_database_goes_to_the_full_check(self):
        self.assertIsNone(self.quick(self.shell("rm a.py"), "--db", os.path.join(self.tmp, "none.db")))

    def test_project_keys_agree_with_resolve(self):
        sub = os.path.join(self.root, "src")
        self.assertIn(resolve(sub).key, prehook.project_keys(sub))  # not a git checkout
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True, capture_output=True)
        self.assertIn(resolve(sub).key, prehook.project_keys(sub))
        self.assertIn(resolve(self.root).key, prehook.project_keys(self.root))

    def test_worktree_is_left_to_git(self):
        Path(self.root, ".git").write_text("gitdir: /somewhere/.git/worktrees/x\n", encoding="utf-8")
        self.assertIsNone(prehook.project_keys(os.path.join(self.root, "src")))

    def test_hook_without_path_uses_the_payload_cwd(self):
        self.lock()
        rc, out, err = self.hook(self.shell("echo x > src/store.py"), path=False, cwd=self.tmp)
        self.assertEqual(rc, 2, out + err)


class InstallHostTests(Base):
    def install(self, flag):
        return self.cli("hook", "install", flag, "--project")

    def test_codex_hooks_json(self):
        target = Path(self.root, ".codex", "hooks.json")
        target.parent.mkdir()
        theirs = {"hooks": {"PreToolUse": [{"hooks": [{"type": "command", "command": "other", "timeout": 10}]}],
                            "Stop": [{"hooks": [{"type": "command", "command": "other"}]}]}}
        target.write_text(json.dumps(theirs), encoding="utf-8")
        code, out = self.install("--codex")
        self.assertEqual(code, 0, out)
        self.assertIn("/hooks", out)
        data = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual(data["hooks"]["Stop"], theirs["hooks"]["Stop"])
        self.assertEqual(data["hooks"]["PreToolUse"][0], theirs["hooks"]["PreToolUse"][0])  # position kept
        mine = data["hooks"]["PreToolUse"][1]
        self.assertEqual(mine["matcher"], "Bash|apply_patch|Edit|Write")
        self.assertIn("hook pre-edit --agent codex", mine["hooks"][0]["command"])
        self.assertEqual(json.loads(Path(str(target) + ".bak").read_text(encoding="utf-8")), theirs)
        code, out = self.install("--codex")
        self.assertIn("already installed", out)
        self.assertEqual(len(json.loads(target.read_text(encoding="utf-8"))["hooks"]["PreToolUse"]), 2)

    def test_gemini_settings_json(self):
        target = Path(self.root, ".gemini", "settings.json")
        target.parent.mkdir()
        theirs = {"mcpServers": {"x": {"command": "y"}},
                  "hooks": {"BeforeTool": [{"hooks": [{"type": "command", "command": "other", "timeout": 10000}]}]}}
        target.write_text(json.dumps(theirs), encoding="utf-8")
        code, out = self.install("--gemini")
        self.assertEqual(code, 0, out)
        data = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual(data["mcpServers"], theirs["mcpServers"])
        self.assertEqual(data["hooks"]["BeforeTool"][0], theirs["hooks"]["BeforeTool"][0])
        mine = data["hooks"]["BeforeTool"][1]
        self.assertEqual(mine["matcher"], "^(write_file|replace|run_shell_command)$")
        self.assertIn("hook pre-edit --agent gemini", mine["hooks"][0]["command"])
        self.assertTrue(Path(str(target) + ".bak").exists())
        code, out = self.install("--gemini")
        self.assertIn("already installed", out)
        self.assertEqual(len(json.loads(target.read_text(encoding="utf-8"))["hooks"]["BeforeTool"]), 2)

    def test_new_file_is_created_without_a_backup(self):
        code, out = self.install("--gemini")
        self.assertEqual(code, 0, out)
        self.assertTrue(Path(self.root, ".gemini", "settings.json").exists())
        self.assertFalse(Path(self.root, ".gemini", "settings.json.bak").exists())

    def test_unreadable_file_is_left_alone(self):
        target = Path(self.root, ".codex", "hooks.json")
        target.parent.mkdir()
        target.write_text("{not json", encoding="utf-8")
        code, out = self.install("--codex")
        self.assertEqual(code, 1, out)
        self.assertEqual(target.read_text(encoding="utf-8"), "{not json")

    def test_claude_matcher_covers_the_shell_and_an_old_install_is_widened(self):
        target = Path(self.root, ".claude", "settings.json")
        target.parent.mkdir()
        old = {"hooks": {"PreToolUse": [{"matcher": "Edit|Write|MultiEdit", "hooks": [
            {"type": "command", "command": "memdex hook pre-edit --agent claude"}]}]}}
        target.write_text(json.dumps(old), encoding="utf-8")
        code, out = self.cli("hook", "install", "--claude", "--project")
        self.assertEqual(code, 0, out)
        entries = json.loads(target.read_text(encoding="utf-8"))["hooks"]["PreToolUse"]
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["matcher"], "Edit|Write|MultiEdit|NotebookEdit|Bash|PowerShell")
        self.assertEqual(entries[0]["hooks"][0]["command"], "memdex hook pre-edit --agent claude")


if __name__ == "__main__":
    unittest.main()
