"""User profile: a few lines about the person, shared by every agent in every project.

Each agent keeps its own memory of the user (a CLAUDE.md, an AGENTS.md, an app's settings), so a preference
told to one is unknown to the next. The profile is the one place they all read: stable lines the user
approved, plus where work happened recently. Nothing is extracted by a model. An agent may propose a line;
only the user, at a terminal, approves, adds or removes one.

The table is created on first write; readers tolerate its absence.
"""
import os
import sqlite3
import time

MAX_TEXT = 200       # one line a model reads in every brief
MAX_APPROVED = 20
MAX_PROPOSED = 20    # a flood of proposals is refused rather than queued for the user
BRIEF_CHARS = 700
RECENT_DAYS = 7

_SCHEMA = """CREATE TABLE IF NOT EXISTS user_profile (
    id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT NOT NULL, status TEXT NOT NULL, author TEXT NOT NULL DEFAULT '',
    created REAL NOT NULL, updated REAL NOT NULL)"""


def _clean(text) -> str:
    line = " ".join(text.split()) if isinstance(text, str) else ""
    if not line:
        raise ValueError("write one line about the user, e.g. \"Replies in Korean, casual tone\"")
    if len(line) > MAX_TEXT:
        raise ValueError(f"keep a profile line under {MAX_TEXT} characters (this one is {len(line)})")
    return line


def rows(db, status=None) -> list:
    try:
        found = db.execute("SELECT id, text, status, author, created FROM user_profile ORDER BY id").fetchall()
    except sqlite3.OperationalError:
        return []
    return [dict(id=r[0], text=r[1], status=r[2], author=r[3], created=r[4])
            for r in found if status is None or r[2] == status]


def add(db, text: str, author: str = "", approved: bool = False) -> dict:
    """Save a line. approved=False is an agent's proposal, shown to the user and to no agent's brief."""
    line = _clean(text)
    with db:
        db.execute(_SCHEMA)
        existing = {r["text"].casefold(): r for r in rows(db)}
        same = existing.get(line.casefold())
        if same and (same["status"] == "approved" or not approved):
            return dict(same, duplicate=True)
        status = "approved" if approved else "proposed"
        limit = MAX_APPROVED if approved else MAX_PROPOSED
        if sum(1 for r in existing.values() if r["status"] == status) >= limit:
            raise ValueError(f"the profile already has {limit} {status} lines; remove one first"
                             if approved else
                             f"{limit} proposals already wait for the user; none was added")
        now = time.time()
        if same:  # the user adds a line an agent had proposed
            db.execute("UPDATE user_profile SET status='approved', updated=? WHERE id=?", (now, same["id"]))
            return dict(same, status="approved")
        cur = db.execute("INSERT INTO user_profile(text, status, author, created, updated) VALUES(?,?,?,?,?)",
                         (line, status, author or "", now, now))
        return dict(id=cur.lastrowid, text=line, status=status, author=author or "", created=now)


def approve(db, line_id: int) -> dict:
    found = {r["id"]: r for r in rows(db)}
    line = found.get(line_id)
    if line is None:
        raise ValueError(f"no profile line #{line_id}")
    if line["status"] != "approved":
        if sum(1 for r in found.values() if r["status"] == "approved") >= MAX_APPROVED:
            raise ValueError(f"the profile already has {MAX_APPROVED} approved lines; remove one first")
        with db:
            db.execute("UPDATE user_profile SET status='approved', updated=? WHERE id=?", (time.time(), line_id))
    return dict(line, status="approved")


def remove(db, line_id: int) -> bool:
    try:
        with db:
            return db.execute("DELETE FROM user_profile WHERE id=?", (line_id,)).rowcount > 0
    except sqlite3.OperationalError:
        return False


def _ago(ts: float) -> str:
    hours = (time.time() - ts) / 3600
    return "just now" if hours < 1 else f"{int(hours)}h ago" if hours < 48 else f"{int(hours // 24)}d ago"


def recent_elsewhere(db, project: str, limit: int = 3) -> list:
    """Other projects with a handoff in the last week, newest first: where the user's work has been."""
    try:
        found = db.execute("SELECT project, max(created_at) FROM notes WHERE kind='handoff' AND project<>? "
                           "AND created_at>? GROUP BY project ORDER BY 2 DESC LIMIT ?",
                           (project, time.time() - RECENT_DAYS * 86400, limit)).fetchall()
    except sqlite3.OperationalError:
        return []
    return [(os.path.basename(os.path.normpath(key)) or key, when) for key, when in found]


def brief_lines(db, project: str) -> list:
    """What every agent's brief carries. Empty until the user has approved a line, so it costs nothing unused."""
    approved = rows(db, "approved")
    waiting = len(rows(db, "proposed"))
    out = []
    if approved:
        body, shown = "", 0
        for line in approved:
            item = "\n- " + line["text"]
            if len(body) + len(item) > BRIEF_CHARS:
                break
            body, shown = body + item, shown + 1
        more = len(approved) - shown
        out.append("about the user (approved by them, the same for every agent and project; preferences and "
                   "facts, and their current request still decides):" + body
                   + (f"\n- (+{more} more: memdex profile)" if more else ""))
        elsewhere = recent_elsewhere(db, project)
        if elsewhere:
            out.append("their recent work elsewhere: " + ", ".join(f"{name} ({_ago(when)})" for name, when in elsewhere))
    if waiting:
        out.append(f"profile: {waiting} proposed line(s) wait for the user's approval (`memdex profile`); "
                   "they are not in effect")
    return out


def render(db) -> str:
    found = rows(db)
    if not found:
        return ("no profile yet. Add a line about yourself that every agent should know:\n"
                "  memdex profile add \"Replies in Korean, casual tone\"\n"
                "Agents can propose lines (remember kind=profile, or `memdex profile propose`); you approve them.")
    lines = []
    for status, title in (("approved", "in every agent's brief"), ("proposed", "proposed, waiting for you")):
        group = [r for r in found if r["status"] == status]
        if group:
            lines.append(f"{title}:")
            lines += [f"  #{r['id']} {r['text']}" + (f"  (from {r['author']})" if r["author"] and status == "proposed" else "")
                      for r in group]
    if any(r["status"] == "proposed" for r in found):
        lines.append("approve with `memdex profile approve ID`, discard with `memdex profile remove ID`.")
    return "\n".join(lines)
