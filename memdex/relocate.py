"""Follow a project folder that moved: carry its notes, tasks and messages to the new key.

A project's key is the real path of its folder. Move the folder (another drive, a new
parent) and every agent that opens it afterwards gets a new key, and with it an empty
brief: the history still sits under the old path. When the old path was left behind as
a link or junction it still resolves, so the pairing is certain and ``candidates`` finds
it. A folder that moved without leaving a link is paired by hand with ``--from/--to``.

The file index is not moved. It is a cache keyed by the folder itself and rebuilds on
the next brief.
"""
from __future__ import annotations

import json
import os
from typing import Any, Optional

from . import project as projects
from .database import write_transaction

# Search rows of these sources carry a project key in ``scope``; file rows carry a root.
KEYED_SOURCES = ("note",)
PREFS_KEY = "project_groups_v1"


def _tables(db) -> dict[str, bool]:
    """Every ordinary table with a ``project`` column -> whether that column is part of its key."""
    found = {}
    for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' "
                              "AND sql NOT LIKE 'CREATE VIRTUAL%'").fetchall():
        columns = db.execute(f'PRAGMA table_info("{name}")').fetchall()
        for column in columns:
            if column[1] == "project":
                found[name] = bool(column[5])
    return found


def keys(db) -> dict[str, int]:
    """Project keys in use and how many rows each one holds."""
    counts: dict[str, int] = {}
    for table in _tables(db):
        for key, n in db.execute(f'SELECT project, COUNT(*) FROM "{table}" '
                                 "WHERE project IS NOT NULL AND project NOT IN ('', '*') GROUP BY project"):
            counts[key] = counts.get(key, 0) + n
    return counts


def candidates(db) -> list[dict[str, Any]]:
    """Keys whose folder still opens but now resolves to a different project."""
    counts = keys(db)
    found = []
    for old in sorted(counts):
        if not os.path.isabs(old) or not os.path.isdir(old):
            continue
        try:
            new = projects.resolve(old).key
        except OSError:
            continue
        if new != old:
            found.append(dict(old=old, new=new, rows=counts[old], existing=counts.get(new, 0)))
    return found


def _rewrite(value, old, new):
    """Replace the key wherever a preferences document names it; a list keeps one copy."""
    if isinstance(value, str):
        return new if value == old else value
    if isinstance(value, list):
        out = []
        for item in (_rewrite(item, old, new) for item in value):
            if not (isinstance(item, str) and item == new and new in out):
                out.append(item)
        return out
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            target = new if key == old else key
            if target == new and key == old and new in value:
                continue  # the new key already has its own setting
            out[target] = _rewrite(item, old, new)
        return out
    return value


def move(db, old: str, new: str) -> dict[str, Any]:
    """Re-key one project inside the caller's transaction. Returns what moved, per table.

    Records (messages, notes, tasks) always move. Per-project state that already exists
    under the new key wins, except the inbox cursor (the further one is kept, so read
    mail stays read) and counters (added together).
    """
    if not old or not new or old == new or "*" in (old, new):
        raise ValueError("relocate needs two different project keys")
    report: dict[str, Any] = dict(old=old, new=new, moved={}, merged={})
    tables = _tables(db)
    if "cursors" in tables:
        db.execute("UPDATE cursors SET last_id = MAX(last_id, COALESCE((SELECT o.last_id FROM cursors o "
                   "WHERE o.project=? AND o.agent=cursors.agent), 0)) WHERE project=?", (old, new))
    if "search_stats" in tables:
        db.execute("UPDATE search_stats SET value = value + COALESCE((SELECT o.value FROM search_stats o "
                   "WHERE o.project=? AND o.name=search_stats.name), 0) WHERE project=?", (old, new))
    for table, keyed in sorted(tables.items()):
        moved = db.execute(f'UPDATE OR IGNORE "{table}" SET project=? WHERE project=?', (new, old)).rowcount
        left = db.execute(f'SELECT COUNT(*) FROM "{table}" WHERE project=?', (old,)).fetchone()[0]
        if left and keyed:
            db.execute(f'DELETE FROM "{table}" WHERE project=?', (old,))
            report["merged"][table] = left
        elif left and table == "messages":
            # Only the retry key can collide; the message itself must not be lost to it.
            moved += db.execute("UPDATE messages SET project=?, request_key=NULL, request_hash=NULL "
                                "WHERE project=?", (new, old)).rowcount
        elif left:
            raise ValueError(f"{table}: {left} row(s) under {old} collide with rows under {new}")
        if moved:
            report["moved"][table] = moved
    names = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    marks = ",".join("?" * len(KEYED_SOURCES))
    for table in ("fts_map", "vectors"):
        if table in names:
            moved = db.execute(f"UPDATE OR IGNORE {table} SET scope=? WHERE scope=? AND src IN ({marks})",
                               (new, old, *KEYED_SOURCES)).rowcount
            if moved:
                report["moved"][table] = moved
    if "summaries" in names:
        # A summary remembers which project's file it described ("<key>::<path>"); that is how an edited
        # file still finds its previous summary and says which symbols changed.
        moved = db.execute("UPDATE summaries SET path_hint = ? || substr(path_hint, ?) "
                           "WHERE substr(path_hint, 1, ?) = ?",
                           (new, len(old) + 1, len(old) + 2, old + "::")).rowcount
        if moved:
            report["moved"]["summaries"] = moved
    if "studio_project_prefs" in names:
        row = db.execute("SELECT value FROM studio_project_prefs WHERE key=?", (PREFS_KEY,)).fetchone()
        if row:
            try:
                before = json.loads(row[0])
            except ValueError:
                before = None
            after = _rewrite(before, old, new)
            if before is not None and after != before:
                db.execute("UPDATE studio_project_prefs SET value=? WHERE key=?",
                           (json.dumps(after, ensure_ascii=False, sort_keys=True), PREFS_KEY))
                report["moved"]["studio_project_prefs"] = 1
    return report


def apply(db, pairs: Optional[list[tuple[str, str]]] = None) -> list[dict[str, Any]]:
    """Move every pair, or every candidate, in one transaction: all of it lands or none."""
    with write_transaction(db):
        if pairs is None:
            pairs = [(c["old"], c["new"]) for c in candidates(db)]
        return [move(db, old, new) for old, new in pairs]
