"""Team roster: which agent, on which model, plays which role in a project.

A role is a name the human gives to a seat (pm, reviewer, art); the roster maps it to an agent and,
optionally, the model that seat should run on. It is used in three places:

- the brief tells each agent the roster and which seat is its own;
- `owner="role:reviewer"` on a task resolves to that seat's agent and remembers the seat;
- the assigned-work dispatcher starts the agent on the seat's model when it wakes it for such a task.

A roster entry under project "*" is the machine-wide default; a project's own entry for the same
role replaces it. The tables are created on first write, so readers tolerate their absence.
"""
import re
import sqlite3
import time

GLOBAL = "*"
ROLE = re.compile(r"[^\W_][\w-]{0,31}")
AGENT = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
# The model reaches a CLI as one argv item, on Windows through cmd.exe for a .cmd launcher: no spaces,
# quotes or shell metacharacters.
MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/\[\]-]{0,79}")
# Agents the assigned-work dispatcher can start itself, and how the model reaches each.
LAUNCHED = {"claude": "Claude Code (--model)", "gpt": "Codex CLI (-m)", "qwen-code": "local Ollama model"}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS team_roles (
    project TEXT NOT NULL, role TEXT NOT NULL, agent TEXT NOT NULL, model TEXT NOT NULL DEFAULT '',
    does TEXT NOT NULL DEFAULT '', updated REAL NOT NULL, PRIMARY KEY(project, role));
CREATE TABLE IF NOT EXISTS team_task_roles (
    project TEXT NOT NULL, task INTEGER NOT NULL, role TEXT NOT NULL, PRIMARY KEY(project, task));
CREATE TABLE IF NOT EXISTS team_role_guides (
    project TEXT NOT NULL, role TEXT NOT NULL, note INTEGER NOT NULL, PRIMARY KEY(project, role));
CREATE TABLE IF NOT EXISTS team_role_lessons (
    project TEXT NOT NULL, role TEXT NOT NULL, note INTEGER NOT NULL, promoted INTEGER NOT NULL DEFAULT 0,
    created REAL NOT NULL, PRIMARY KEY(project, role, note));
"""

# Columns added after 0.6.0. CREATE IF NOT EXISTS does not alter an existing table, so writers top
# these up; readers tolerate their absence the same way they tolerate a missing table.
_LATE_COLUMNS = {"team_roles": (("readonly", "INTEGER NOT NULL DEFAULT 0"),)}


def _ensure_schema(db) -> None:
    db.executescript(_SCHEMA)
    for table, columns in _LATE_COLUMNS.items():
        for name, decl in columns:
            try:
                db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")
            except sqlite3.OperationalError:
                pass  # already there


def _has_readonly(db) -> bool:
    try:
        return any(row[1] == "readonly" for row in db.execute("PRAGMA table_info(team_roles)"))
    except sqlite3.OperationalError:
        return False


def family(agent: str) -> str:
    return (agent or "").lower().partition("@")[0].partition("/")[0]


def _role(value) -> str:
    role = value.strip().lower() if isinstance(value, str) else ""
    if not ROLE.fullmatch(role):
        raise ValueError("a role is 1-32 letters, digits, '-' or '_', starting with a letter or digit")
    return role


def set_role(db, project: str, role: str, agent: str, model: str = "", does: str = "",
             guide=None, readonly: bool = False) -> dict:
    role, agent = _role(role), family(agent.strip() if isinstance(agent, str) else "")
    model = (model or "").strip()
    does = " ".join((does or "").split())[:160]
    if not AGENT.fullmatch(agent):
        raise ValueError("name the agent as it signs in to memdex, e.g. claude, gpt, deepseek, qwen-code")
    if model and not MODEL.fullmatch(model):
        raise ValueError("a model id is letters, digits and . _ : / [ ] - without spaces (max 80)")
    if guide is not None:
        # The seat's standing instructions live in an ordinary note: it can cite files, be superseded,
        # and is flagged when those files change. The roster only points at it.
        if project == GLOBAL:
            raise ValueError("a guide is a note in one project; set it on the project's role, not with --global")
        found = db.execute("SELECT archived FROM notes WHERE id=? AND project=?", (guide, project)).fetchone()
        if found is None:
            raise ValueError(f"no note #{guide} in this project to use as the guide (save one with remember)")
        if found[0]:
            raise ValueError(f"note #{guide} is archived; point the guide at a current note")
    with db:
        _ensure_schema(db)
        db.execute("DELETE FROM team_role_guides WHERE project=? AND role=?", (project, role))
        if guide is not None:
            db.execute("INSERT INTO team_role_guides VALUES(?,?,?)", (project, role, guide))
        db.execute("INSERT INTO team_roles(project, role, agent, model, does, updated, readonly) "
                   "VALUES(?,?,?,?,?,?,?) ON CONFLICT(project, role) DO UPDATE SET "
                   "agent=excluded.agent, model=excluded.model, does=excluded.does, "
                   "updated=excluded.updated, readonly=excluded.readonly",
                   (project, role, agent, model, does, time.time(), int(bool(readonly))))
    return dict(role=role, agent=agent, model=model, does=does, guide=guide, readonly=bool(readonly))


def remove_role(db, project: str, role: str) -> bool:
    role = _role(role)
    try:
        with db:
            removed = db.execute("DELETE FROM team_roles WHERE project=? AND role=?", (project, role)).rowcount > 0
        try:
            with db:
                db.execute("DELETE FROM team_role_guides WHERE project=? AND role=?", (project, role))
        except sqlite3.OperationalError:
            pass  # a roster written before guides existed
        return removed
    except sqlite3.OperationalError:
        return False


def roster(db, project: str) -> dict:
    """role -> {role, agent, model, does, scope, guide}; the project's entry wins over the machine-wide one."""
    ro = ", readonly" if _has_readonly(db) else ", 0"
    try:
        rows = db.execute(f"SELECT project, role, agent, model, does{ro} FROM team_roles WHERE project IN (?, ?) "
                          "ORDER BY project=? , role", (project, GLOBAL, project)).fetchall()
    except sqlite3.OperationalError:
        return {}
    seats = {}
    for scope, role, agent, model, does, readonly in rows:  # machine-wide rows first, then the project's own
        seats[role] = dict(role=role, agent=agent, model=model, does=does, readonly=bool(readonly),
                           scope="machine" if scope == GLOBAL else "project", guide=None)
    for role, note in _guides(db, project).items():
        if role in seats and seats[role]["scope"] == "project":
            seats[role]["guide"] = note
    return dict(sorted(seats.items()))


def _guides(db, project: str) -> dict:
    """role -> the guide note to read now: {id, title, archived}. A superseded note leads to its successor."""
    try:
        pointed = db.execute("SELECT role, note FROM team_role_guides WHERE project=?", (project,)).fetchall()
    except sqlite3.OperationalError:
        return {}
    guides = {}
    for role, note_id in pointed:
        current = None
        for _ in range(20):  # bounded: a supersedes chain is short, and a cycle must not hang a brief
            row = db.execute("SELECT id, title, archived, superseded_by FROM notes WHERE id=? AND project=?",
                             (note_id, project)).fetchone()
            if row is None:
                break
            current = dict(id=row[0], title=row[1] or "", archived=bool(row[2]) and not row[3])
            if not row[3]:
                break
            note_id = row[3]
        if current:
            guides[role] = current
    return guides


def resolve_owner(db, project: str, owner: str):
    """`role:NAME` -> (agent, role); any other owner passes through as (owner, None)."""
    text = (owner or "").strip()
    if not text.lower().startswith("role:"):
        return owner, None
    role = _role(text[5:])
    seat = roster(db, project).get(role)
    if seat is None:
        known = ", ".join(roster(db, project)) or "none yet"
        raise ValueError(f"no '{role}' role in this project's team (roles: {known}); "
                         f"a human adds one with `memdex team set {role} AGENT`")
    return seat["agent"], role


def bind_task(db, project: str, task_id: int, role) -> None:
    """Remember the seat a task was assigned through; None forgets it (the owner was named directly)."""
    try:
        with db:
            if role is None:
                db.execute("DELETE FROM team_task_roles WHERE project=? AND task=?", (project, task_id))
            else:
                db.executescript(_SCHEMA)
                db.execute("INSERT OR REPLACE INTO team_task_roles VALUES(?,?,?)", (project, task_id, role))
    except sqlite3.OperationalError:
        if role is not None:
            raise


def task_seat(db, project: str, task_id: int, owner: str):
    """The seat a task is held through, if its owner is still that seat's agent; else None.

    Read at launch time, so changing a role's model applies to tasks already assigned through it.
    """
    try:
        row = db.execute("SELECT role FROM team_task_roles WHERE project=? AND task=?", (project, task_id)).fetchone()
    except sqlite3.OperationalError:
        return None
    seat = roster(db, project).get(row[0]) if row else None
    if seat is None or seat["agent"] != family(owner):
        return None
    if seat["model"] and not MODEL.fullmatch(seat["model"]):
        return None  # never hand an unvetted string to a launcher
    return seat


def bound_role(db, project: str, task_id: int):
    """The seat name a task was assigned through, or None; unlike task_seat it survives owner changes."""
    try:
        row = db.execute("SELECT role FROM team_task_roles WHERE project=? AND task=?",
                         (project, int(task_id))).fetchone()
    except sqlite3.OperationalError:
        return None
    return row[0] if row else None


def add_lesson(db, project: str, role: str, note_id: int) -> None:
    """Link a verification-time lesson note to a seat; `promote` previews it for the human later."""
    role = _role(role)
    with db:
        _ensure_schema(db)
        db.execute("INSERT OR IGNORE INTO team_role_lessons(project, role, note, promoted, created) "
                   "VALUES(?,?,?,0,?)", (project, role, note_id, time.time()))


def lessons(db, project: str, role: str) -> list:
    """Unpromoted lesson notes for a seat, oldest first: {note, title, body, author, archived}."""
    try:
        rows = db.execute(
            "SELECT l.note, n.title, n.body, n.author, n.archived, n.superseded_by "
            "FROM team_role_lessons l JOIN notes n ON n.id=l.note AND n.project=l.project "
            "WHERE l.project=? AND l.role=? AND l.promoted=0 ORDER BY l.note", (project, _role(role))).fetchall()
    except sqlite3.OperationalError:
        return []
    return [dict(note=r[0], title=r[1] or "", body=r[2] or "", author=r[3] or "")
            for r in rows if not r[4] and not r[5]]  # an archived or superseded lesson is withdrawn


def mark_promoted(db, project: str, role: str, note_ids) -> None:
    with db:
        db.executemany("UPDATE team_role_lessons SET promoted=1 WHERE project=? AND role=? AND note=?",
                       [(project, _role(role), int(n)) for n in note_ids])


def set_guide(db, project: str, role: str, note_id: int) -> None:
    """Repoint a seat's guide (after a promote superseded the old note); the seat itself is untouched."""
    role = _role(role)
    with db:
        _ensure_schema(db)
        db.execute("DELETE FROM team_role_guides WHERE project=? AND role=?", (project, role))
        db.execute("INSERT INTO team_role_guides VALUES(?,?,?)", (project, role, note_id))


def _seat(seat) -> str:
    return (f"{seat['role']}={seat['agent']}" + (f" ({seat['model']})" if seat["model"] else "")
            + (" [read-only]" if seat.get("readonly") else ""))


def brief_line(db, project: str, agent: str) -> str:
    seats = roster(db, project)
    if not seats:
        return ""
    mine = [s for s in seats.values() if s["agent"] == family(agent)]
    line = "team: " + " · ".join(_seat(s) for s in seats.values())
    if mine:
        line += " — your role: " + "; ".join(s["role"] + (f" ({s['does']})" if s["does"] else "") for s in mine)
        guides = [f"note({s['guide']['id']})" for s in mine if s["guide"] and not s["guide"]["archived"]]
        if guides:
            line += " · read your role's guide first: " + ", ".join(guides)
    return line + " · assign by seat with owner=role:NAME"


def render(db, project: str) -> str:
    seats = roster(db, project)
    if not seats:
        return ("no team roles yet. Add one: memdex team set reviewer deepseek --does \"code review\"\n"
                "  --model ID sets the model that seat runs on; --global makes it the default for every project.")
    lines = []
    for seat in seats.values():
        launch = LAUNCHED.get(seat["agent"])
        how = (f"started by memdex: {launch}" if launch else "started by its own app; the model is a note")
        lines.append(f"{seat['role']:<12} {seat['agent']:<12} {seat['model'] or '(agent default)':<28} "
                     f"[{seat['scope']}]" + (" [read-only]" if seat.get("readonly") else "") + f" {how}"
                     + (f" — {seat['does']}" if seat["does"] else ""))
        guide = seat["guide"]
        if guide:
            lines.append(f"{'':<12} guide: note #{guide['id']} {guide['title'][:70]}"
                         + (" (archived: point it at a current note)" if guide["archived"] else ""))
        waiting = lessons(db, project, seat["role"]) if seat["scope"] == "project" else []
        if waiting:
            lines.append(f"{'':<12} {len(waiting)} lesson(s) await promotion: memdex team promote {seat['role']}")
    return "\n".join(lines)
