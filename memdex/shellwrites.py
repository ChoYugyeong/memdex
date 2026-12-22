"""Which files a shell command is about to write, as far as its text says.

The pre-edit hook asks this before a Bash, PowerShell or cmd call runs. A command line cannot be fully
understood without running it, so this reads the common, literal forms and stays silent on the rest:
redirections, the file-changing commands of sh, PowerShell and cmd, in-place editors, formatters, the
git subcommands that rewrite the working tree, a patch passed to apply_patch, and a command nested in
`bash -c` / `powershell -Command` / `cmd /c`. A command it does not know is taken to read. Paths built
from variables, command substitution, `xargs`, `find -exec` and what a script or interpreter writes
are not seen.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

W, OP, OUT, IN = "w", "op", ">", "<"

# Commands whose every path argument is changed or removed.
ALL = {
    "rm", "rmdir", "unlink", "shred", "truncate", "tee", "del", "erase", "rd",
    "remove-item", "ri", "set-content", "sc", "add-content", "ac", "clear-content", "clc", "out-file",
    "new-item", "ni", "tee-object", "export-csv", "epcsv", "dos2unix", "unix2dos",
}
# The sources go away and the last argument is written.
MOVE = {"mv", "move", "move-item", "mi", "ren", "rename", "rename-item", "rni"}
# Only the last argument (or -Destination) is written.
COPY = {"cp", "copy", "copy-item", "cpi", "xcopy", "robocopy", "install", "rsync", "ln", "scp"}
# Rewrite the files they are given unless told to only report.
FORMATTERS = {"black", "isort", "rustfmt", "autopep8", "gofmt", "prettier", "eslint", "ruff", "clang-format"}
FORMATTER_WRITES = {"black": None, "isort": None, "rustfmt": None,
                    "autopep8": ("-i", "--in-place"), "gofmt": ("-w",), "prettier": ("--write", "-w"),
                    "eslint": ("--fix",), "ruff": ("--fix", "format"), "clang-format": ("-i",)}
REPORT_ONLY = {"--check", "--diff", "-n", "--dry-run", "-l", "--list-different"}
IN_PLACE = {"sed": re.compile(r"^(-[A-Za-z]*i|--in-place)"), "gsed": re.compile(r"^(-[A-Za-z]*i|--in-place)"),
            "perl": re.compile(r"^-[pnlae0]*i"), "ruby": re.compile(r"^-[pnlae0]*i")}
WRAPPERS = {"sudo", "env", "command", "exec", "time", "nohup", "nice", "builtin", "&", ".", "call", "start"}
CHDIR = {"cd", "pushd", "chdir", "set-location", "sl", "push-location"}
SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
POWERSHELLS = {"powershell", "pwsh"}
# PowerShell parameters whose value is not a path.
VALUE_PARAMS = {"-value", "-encoding", "-filter", "-include", "-exclude", "-itemtype", "-type", "-inputobject",
                "-newname", "-credential", "-stream", "-delimiter", "-erroraction", "-ea"}
DEVICES = {"/dev/null", "nul", "$null", "/dev/stdout", "/dev/stderr", "con", "-"}
NET_WRITE = re.compile(r"::\s*(WriteAll\w+|AppendAll\w+|Delete|Move|Copy|Replace|Create\w*|OpenWrite)\s*$", re.I)
PATCH_FILE = re.compile(r"^\*\*\* (?:Add|Update|Delete) File: (.+?)\s*$|^\*\*\* Move to: (.+?)\s*$", re.M)
HEREDOC = re.compile(r"<<-?[ \t]*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")


@dataclass
class Writes:
    """`paths` are as written in the command, joined to any `cd` before them (relative ones are relative to
    where the command starts). `tree` names commands that rewrite the working tree without naming a file."""
    paths: list = field(default_factory=list)
    tree: list = field(default_factory=list)

    def add(self, cwd, path: str) -> None:
        path = path.strip()
        if not path or path.lower() in DEVICES or re.search(r"[$%`]", path):
            return  # a device, or built from a variable: unknown
        if path.startswith("~"):
            path = os.path.expanduser(path)
        if not os.path.isabs(path) and not re.match(r"^[A-Za-z]:[\\/]", path):
            if cwd is None:
                return  # after a `cd` to somewhere unknown
            path = os.path.join(cwd, path) if cwd else path
        if path not in self.paths:
            self.paths.append(path)


def patch_paths(text: str) -> list:
    """Every file an apply_patch envelope adds, updates, deletes or moves to."""
    return [a or b for a, b in PATCH_FILE.findall(text or "")]


def _strip_bodies(text: str) -> str:
    """Drop here-document and PowerShell here-string bodies: they are data, not commands."""
    text = re.sub(r"@(['\"])\r?\n.*?\r?\n\1@", "''", text, flags=re.S)
    lines, out, until = text.split("\n"), [], None
    for line in lines:
        if until is not None:
            if line.strip() == until:
                until = None
            continue
        out.append(line)
        m = HEREDOC.search(line)
        if m and "<<<" not in line[max(0, m.start() - 1):m.start() + 3]:
            until = m.group(2)
    return "\n".join(out)


def tokens(text: str) -> list:
    """(kind, text) pairs: words with quotes removed, operators that end a command, redirections."""
    out, buf, quoted, i, n = [], [], False, 0, len(text)

    def flush():
        nonlocal quoted
        if buf or quoted:
            out.append((W, "".join(buf)))
        buf.clear()
        quoted = False

    while i < n:
        c = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if c == "'":
            j = text.find("'", i + 1)
            j = n if j < 0 else j
            buf.append(text[i + 1:j])
            quoted, i = True, j + 1
        elif c == '"':
            i, quoted = i + 1, True
            while i < n and text[i] != '"':
                if text[i] in "\\`" and i + 1 < n and text[i + 1] in '"\\$`':
                    i += 1
                buf.append(text[i])
                i += 1
            i += 1
        elif c == "\\" and nxt and nxt in " \t\n\"'\\$;&|<>()*":
            if nxt != "\n":
                buf.append(nxt)
            i += 2
        elif c == "`" and nxt in ("\n", "\r"):
            i += 3 if text[i + 1:i + 3] == "\r\n" else 2  # PowerShell line continuation
        elif c in " \t\r":
            flush()
            i += 1
        elif c == "#" and not buf and not quoted:
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif c == "$" and nxt == "{":
            j = text.find("}", i)
            j = n - 1 if j < 0 else j
            buf.append(text[i:j + 1])
            i = j + 1
        elif c == ">":
            if buf and not quoted and "".join(buf) in ("&", "*") or "".join(buf).isdigit() and not quoted:
                buf.clear()  # a file descriptor: 2>, &>, *>
            flush()
            i += 1
            while i < n and text[i] in ">|":
                i += 1
            if i < n and text[i] == "&":
                i += 1
                while i < n and (text[i].isdigit() or text[i] == "-"):
                    i += 1  # 2>&1 goes to a descriptor, not a file
                continue
            out.append((OUT, ">"))
        elif c == "<":
            flush()
            while i < n and text[i] == "<":
                i += 1
            out.append((IN, "<"))
        elif c in ";\n(){}`" or c in "&|":
            if c == "&" and nxt == ">":
                buf.append(c)
                i += 1
                continue
            flush()
            out.append((OP, c))
            i += 2 if c in "&|" and nxt == c else 1
        else:
            buf.append(c)
            i += 1
    flush()
    return out


def _name(word: str) -> str:
    name = word.replace("\\", "/").rsplit("/", 1)[-1].lower()
    return name[:-4] if name.endswith((".exe", ".cmd", ".bat")) else name


def _flag(word: str) -> bool:
    return word.startswith("-") and len(word) > 1


def _positionals(args: list) -> list:
    """Arguments that can be paths: no flags, and not the value of a PowerShell parameter that takes text."""
    out, skip = [], False
    for a in args:
        if skip:
            skip = False
        elif _flag(a):
            skip = a.lower() in VALUE_PARAMS
        else:
            out.append(a)
    return out


def _param(args: list, *names: str):
    for i, a in enumerate(args[:-1]):
        if a.lower() in names:
            return args[i + 1]
    return None


def _into(found: Writes, cwd, base: str, sources: list, dest: str) -> None:
    """A copy or move into an existing directory writes dest/<name>, not the directory's other files."""
    full = dest if os.path.isabs(dest) or cwd is None else os.path.join(base, cwd, dest)
    if sources and (dest.endswith(("/", "\\")) or os.path.isdir(full)):
        for s in sources:
            found.add(cwd, os.path.join(dest, os.path.basename(s.rstrip("/\\"))))
    else:
        found.add(cwd, dest)


def _git(found: Writes, cwd, base: str, args: list) -> None:
    while args and _flag(args[0]):  # global options before the subcommand
        if args[0] == "-C" and len(args) > 1:
            cwd = None if cwd is None or re.search(r"[$%`]", args[1]) else os.path.join(cwd, args[1])
        args = args[2:] if args[0] in ("-C", "-c", "--git-dir", "--work-tree") else args[1:]
    if not args:
        return
    sub, rest = args[0], args[1:]
    after = rest[rest.index("--") + 1:] if "--" in rest else None
    flags = {a for a in (rest[:rest.index("--")] if "--" in rest else rest) if _flag(a)}
    plain = [a for a in (rest[:rest.index("--")] if "--" in rest else rest) if not _flag(a)]

    def exists(p: str) -> bool:
        return p == "." or bool(re.search(r"[*?\[]", p)) or (
            cwd is not None and os.path.lexists(p if os.path.isabs(p) else os.path.join(base, cwd, p)))

    if sub == "restore":
        if "--staged" in flags and "--worktree" not in flags and "-W" not in flags:
            return
        skip = {_param(rest, "--source", "-s")}
        for p in [a for a in plain if a not in skip] + (after or []):
            found.add(cwd, p)
    elif sub == "checkout":
        if after is None and flags & {"-b", "-B", "--orphan"}:
            return
        for p in (after if after is not None else [a for a in plain if exists(a)]):
            found.add(cwd, p)
    elif sub in ("rm", "mv"):
        if "--cached" in flags or flags & {"-n", "--dry-run"}:
            return
        for p in plain + (after or []):
            found.add(cwd, p)
    elif sub == "reset":
        if "--hard" in flags:
            found.tree.append("git reset --hard")
    elif sub == "stash":
        if plain[:1] and plain[0] not in ("push", "save"):
            return  # list, show, pop, apply, drop, branch, clear
        if after:
            for p in after:
                found.add(cwd, p)
        else:
            found.tree.append("git stash")
    elif sub == "clean":
        short = "".join(a[1:] for a in flags if not a.startswith("--"))
        if ("f" in short or "--force" in flags) and "n" not in short and "--dry-run" not in flags:
            if plain or after:
                for p in plain + (after or []):
                    found.add(cwd, p)
            else:
                found.tree.append("git clean")


def _segment(found: Writes, cwd, base: str, words: list, depth: int):
    """One simple command. Returns the directory later commands start in."""
    while words and (re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", words[0]) or _name(words[0]) in WRAPPERS):
        words = words[1:]
    if not words:
        return cwd
    verb, args = _name(words[0]), words[1:]
    if verb in CHDIR:
        target = (_positionals(args) or [""])[0]
        if not target or cwd is None or re.search(r"[$%`]", target) or target == "-":
            return None if target else cwd
        return os.path.join(cwd, os.path.expanduser(target))
    lowered = [a.lower() for a in args]
    if verb == "git":
        _git(found, cwd, base, args)
    elif verb in SHELLS or verb == "eval":
        script = args if verb == "eval" else next(
            ([args[i + 1]] for i, a in enumerate(args[:-1]) if re.match(r"^-[a-z]*c$", a)), [])
        if script and depth < 3:
            _scan(found, cwd, base, " ".join(script), depth + 1)
    elif verb in POWERSHELLS or verb == "cmd":
        keys = ("/c", "/k") if verb == "cmd" else ("-command", "-c")
        at = next((i for i, a in enumerate(lowered) if a in keys), None)
        script = args[at + 1:] if at is not None else ([] if verb == "cmd" or "-file" in lowered
                                                       else [a for a in args if not _flag(a)])
        if script and depth < 3:
            _scan(found, cwd, base, " ".join(script), depth + 1)
    elif verb in ALL:
        for p in _positionals(args):
            found.add(cwd, p)
    elif verb in MOVE or verb in COPY:
        pos = _positionals(args)
        dest = _param(args, "-destination", "-t", "--target-directory")
        sources = [p for p in pos if p != dest] if dest else pos[:-1]
        dest = dest or (pos[-1] if len(pos) > 1 else None)
        if verb in MOVE:
            for p in sources:
                found.add(cwd, p)
        if dest and verb not in ("ren", "rename", "rename-item", "rni"):
            _into(found, cwd, base, sources, dest)
    elif verb in IN_PLACE:
        if any(IN_PLACE[verb].match(a) for a in args):
            scripts = {args[i + 1] for i, a in enumerate(args[:-1]) if a in ("-e", "-f", "--expression", "--file")}
            files = [p for p in _positionals(args) if p not in scripts]
            for p in files if scripts or any(a.startswith("--expression=") for a in args) else files[1:]:
                found.add(cwd, p)
    elif verb in FORMATTERS:
        need = FORMATTER_WRITES[verb]
        if not REPORT_ONLY & set(args) and (need is None or any(a in need for a in args)):
            for p in _positionals(args):
                if p != "format":
                    found.add(cwd, p)
    elif verb == "dd":
        for a in args:
            if a.startswith("of="):
                found.add(cwd, a[3:])
    elif verb in ("curl", "wget"):
        out = _param(args, "-o", "--output", "-O", "--output-document")
        if out and verb + out != "wget-":
            found.add(cwd, out)
    elif verb == "patch":
        pos = _positionals(args)
        if pos and not {"--dry-run"} & set(args):
            found.add(cwd, pos[0])
    return cwd


def _scan(found: Writes, cwd, base: str, text: str, depth: int = 0):
    for p in patch_paths(text):
        found.add(cwd, p)
    words, redirect, call = [], False, False
    for kind, value in tokens(_strip_bodies(text)) + [(OP, ";")]:
        if kind == W:
            if call:  # [IO.File]::WriteAllText('path', ...): the first argument
                found.add(cwd, value.rstrip(","))
                call = False
            elif redirect == OUT:
                found.add(cwd, value)
            elif redirect != IN:
                words.append(value)
            redirect = False
        elif kind in (OUT, IN):
            redirect = kind
        else:
            call = value == "(" and bool(words) and bool(NET_WRITE.search(words[-1]))
            cwd = _segment(found, cwd, base, words, depth)
            words, redirect = [], False
    return cwd


def writes(command, base: str = "") -> Writes:
    """What `command` (a string, or an argv list) would write when started in `base`."""
    if isinstance(command, (list, tuple)):
        parts = [str(a) for a in command]
        if len(parts) >= 3 and _name(parts[0]) in SHELLS | POWERSHELLS | {"cmd"}:
            command = " ".join(parts[:-1] + ["'" + parts[-1].replace("'", "'\\''") + "'"]) \
                if _name(parts[0]) in SHELLS else " ".join(parts)
        else:
            command = " ".join(parts)
    found = Writes()
    _scan(found, "", base or os.getcwd(), str(command or ""))
    return found
