"""The command's entry point, and the short way out for `hook pre-edit`.

A host runs that hook before every edit and every shell command, and nearly always no file in the project
is claimed. Importing the whole CLI to find that out costs most of a second on a slow machine, so this
module answers the empty case with the standard library alone and hands everything else to `cli.main`.
"""

import json
import os
import sys

# Tool names the hosts send (Claude Code, Codex, Gemini CLI), lower-cased.
EDIT_TOOLS = {"edit", "write", "multiedit", "notebookedit", "str_replace_editor", "apply_patch", "patch",
              "write_file", "replace"}
SHELL_TOOLS = {"bash", "powershell", "run_shell_command", "shell", "exec_command", "local_shell"}

PAYLOAD = None  # what quick() took from stdin, kept for the full check: stdin cannot be read twice


def take_payload() -> dict:
    """The payload quick() already read, or a fresh read of stdin."""
    global PAYLOAD
    payload, PAYLOAD = PAYLOAD, None
    return read_payload() if payload is None else payload


def read_payload() -> dict:
    """The JSON a host pipes to a hook; {} when there is none."""
    if sys.stdin is None or sys.stdin.isatty():
        return {}
    try:
        # Hosts send UTF-8. Text-mode stdin would decode it with the console code page (cp949, cp1252...),
        # which turns a non-ASCII folder name in `cwd` or `transcript_path` into a path that does not exist.
        binary = getattr(sys.stdin, "buffer", None)
        if binary is not None:
            data = binary.read()
            try:
                raw = data.decode("utf-8-sig")
            except UnicodeDecodeError:
                raw = data.decode(sys.stdin.encoding or "utf-8", "replace")
        else:
            raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
    except (OSError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def shell_command(tool_input):
    """The command line of a shell tool call: `command` everywhere, a string or an argv list."""
    if not isinstance(tool_input, dict):
        return ""
    command = tool_input.get("command") or tool_input.get("cmd") or ""
    return command if isinstance(command, (str, list)) else ""


def _option(argv: list, name: str) -> str:
    for i, a in enumerate(argv):
        if a == name and i + 1 < len(argv):
            return argv[i + 1]
        if a.startswith(name + "="):
            return a[len(name) + 1:]
    return ""


def project_keys(start: str):
    """The keys `project.resolve` can give this folder, read from the checkout's files instead of asking
    git; None when that is not certain (git then decides)."""
    if os.environ.get("GIT_DIR") or os.environ.get("GIT_WORK_TREE"):
        return None
    start = os.path.realpath(start)
    if os.path.isfile(start):
        start = os.path.dirname(start)
    here = start
    while True:
        dot = os.path.join(here, ".git")
        if os.path.isdir(dot):
            return {os.path.normcase(here), os.path.normcase(start)}  # the second if git refuses the folder
        if os.path.isfile(dot):
            return None  # a worktree or a submodule: its key is the main checkout's
        parent = os.path.dirname(here)
        if parent == here:
            return {os.path.normcase(start)}  # not a git checkout: the folder itself
        here = parent


def quick(argv: list):
    """0 when the call cannot touch a claimed file, None when the full check has to look."""
    global PAYLOAD
    payload = PAYLOAD = read_payload()
    tool = str(payload.get("tool_name") or "").strip().lower()
    if tool and tool not in EDIT_TOOLS and tool not in SHELL_TOOLS:
        return 0
    if tool in SHELL_TOOLS:
        from .shellwrites import writes
        found = writes(shell_command(payload.get("tool_input")))
        if not found.paths and not found.tree:
            return 0  # the command reads
    db = _option(argv, "--db") or os.path.join(
        os.environ.get("MEMDEX_HOME") or os.path.join(os.path.expanduser("~"), ".memdex"), "memdex.db")
    if not os.path.isfile(db):
        return None
    import sqlite3
    import time
    try:
        con = sqlite3.connect(db, timeout=2)
        try:
            keys = {row[0] for row in con.execute("SELECT DISTINCT project FROM claims WHERE expires_at>?",
                                                  (time.time(),))}
        finally:
            con.close()
    except sqlite3.Error:
        return None
    if not keys:
        return 0
    cwd = payload.get("cwd")
    start = _option(argv, "--path") or (cwd if isinstance(cwd, str) else "") \
        or os.environ.get("MEMDEX_PROJECT") or os.getcwd()
    try:
        mine = project_keys(start)
    except OSError:
        return None
    return 0 if mine is not None and not mine & keys else None


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv[:2] == ["hook", "pre-edit"]:
        code = quick(argv[2:])
        if code is not None:
            return code
    from .cli import main as full
    return full(argv)
