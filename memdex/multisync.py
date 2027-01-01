"""`memdex sync`: one person's machines share notes, handoffs, tasks and (if asked) messages. No server.

`export --sync` and `merge` (sync.py) move one project's notes through a directory. This module is the same
idea for every project at once, in both directions, through a folder that something else carries between
the machines (Syncthing, a shared drive, a USB stick):

    <folder>/machines/<machine>.json                      who this machine is, its number slot, its projects
    <folder>/<machine>/projects/<project id>/notes/<uid>.json
    <folder>/<machine>/projects/<project id>/tasks/<uid>.json      one task with its whole history
    <folder>/<machine>/projects/<project id>/messages/<uid>.json   only when messages are switched on
    <folder>/<machine>/projects/<project id>/team.json
    <folder>/<machine>/summaries/<sha>.json
    <folder>/<machine>/profile.json

- **A machine writes only inside its own folder** and reads the others', so a file carrier never sees two
  machines change one file.
- **One record, one file, rewritten only when it changes.** Reading a folder twice gives the same result and
  a half-copied file is skipped until it is whole, so there is no "how far did I get" to keep in step.
- **A row is recognised by its uid, and keeps its number.** Each machine takes one remainder of 16 for the
  numbers it hands out (store._new_id), so "#412" written in a handoff names the same task everywhere. A
  number that is already taken here, by a row older than that rule, is the one case where an arriving row
  gets a new number; the report lists it.
- **A project is recognised by its first commit**, not by its path: the desktop keeps a repository on G:
  and the laptop on C:. Records of a project this machine has no folder for wait under the key
  `sync:<project id>` and move to the real key the first time the folder is seen.
- **Locks, sessions, inbox cursors and chat routes never travel.** A message that arrives from another
  machine is a record to search and read, not mail: it is addressed to no session here.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import socket
import sqlite3
import time
import uuid
from typing import Any, Optional

from . import __version__, profile, relocate, sync, team
from . import project as projects
from .database import backup_database, write_transaction
from .project import Project
from .store import SCHEMA_VERSION, Store

FORMAT = 2
AUTO_EVERY = 600.0
# A machine on a memdex older than schema v20 does not know `dropped`: it counts such a task as invalid and
# leaves its own copy as it was, so the rest of the sync goes on. It shows dropped once that machine updates.
TASK_STATES = ("todo", "in_progress", "blocked", "reported", "self_verified", "verified", "dropped")
TASK_TEXT = (("owner", 120), ("blocker", 4000), ("report_evidence", 8000), ("verification_evidence", 8000),
             ("reporter", 120), ("verifier", 120), ("drop_reason", 4000), ("dropper", 120))
KINDS = ("notes", "tasks", "messages")
# Credentials with a shape of their own. A record that carries one stays on this machine and is named in
# the report: the folder may be carried by something that keeps history.
_SECRET = re.compile(
    r"\b(?:sk|rk)-[A-Za-z0-9_-]{20,}|\bgh[pousr]_[A-Za-z0-9]{30,}|\bgithub_pat_[A-Za-z0-9_]{30,}"
    r"|\bglpat-[A-Za-z0-9_-]{20,}|\bxox[abprs]-[A-Za-z0-9-]{10,}|\bAKIA[0-9A-Z]{16}\b|\bAIza[0-9A-Za-z_-]{35}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----")
_UID = re.compile(r"[0-9A-Za-z_-]{1,128}")


# ------------------------------------------------------------------ settings kept in the database

def _ensure(db) -> None:
    db.execute("CREATE TABLE IF NOT EXISTS sync_meta(key TEXT PRIMARY KEY, value TEXT)")


def get(db, key: str, default: Optional[str] = None) -> Optional[str]:
    try:
        row = db.execute("SELECT value FROM sync_meta WHERE key=?", (key,)).fetchone()
    except sqlite3.OperationalError:
        return default
    return row[0] if row and row[0] is not None else default


def put(db, key: str, value: Optional[str]) -> None:
    _ensure(db)
    if value is None:
        db.execute("DELETE FROM sync_meta WHERE key=?", (key,))
    else:
        db.execute("INSERT OR REPLACE INTO sync_meta(key, value) VALUES(?,?)", (key, value))
    db.commit()


def get_json(db, key: str, default):
    try:
        value = json.loads(get(db, key) or "")
    except ValueError:
        return default
    return value if isinstance(value, type(default)) else default


def put_json(db, key: str, value) -> None:
    put(db, key, json.dumps(value, ensure_ascii=False, sort_keys=True))


# ------------------------------------------------------------------ this machine

def identity(store: Store, host: Optional[str] = None) -> dict[str, Any]:
    """Who this machine is. A database copied from another machine (a restore, a migration folder) carries
    that machine's id; the host name written beside it gives the copy away, and the copy takes a new id and
    gives up the number slot, which belongs to the machine it was copied from."""
    db = store.db
    _ensure(db)
    host = (host or socket.gethostname() or "machine").strip().lower()[:80]
    mid, saved = get(db, "machine_id"), get(db, "hostname")
    copied = bool(mid and saved and saved != host)
    if copied or not mid:
        mid = uuid.uuid4().hex
        put(db, "machine_id", mid)
        put(db, "hostname", host)
        if copied:
            for key in ("slot", "name", "exported_at", "seen", "contacts"):
                put(db, key, None)
    return {"id": mid, "name": get(db, "name") or host, "host": host, "slot": store.sync_slot(), "copied": copied}


def _read(path: str):
    try:
        if os.path.islink(path) or os.path.getsize(path) > sync.MAX_EXPORT_BYTES:
            return None
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def machines(directory: str) -> dict[str, dict]:
    found = {}
    folder = os.path.join(directory, "machines")
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return found
    for name in names:
        data = _read(os.path.join(folder, name)) if name.endswith(".json") else None
        if data and data.get("id") == name[:-5] and _UID.fullmatch(name[:-5]):
            found[name[:-5]] = data
    return found


def claim_slot(store: Store, me: dict, others: dict[str, dict]) -> int:
    """Take a remainder no other machine has. Two machines that picked the same one before they met settle
    it without being asked: the one whose id sorts later moves."""
    taken = {info.get("slot"): mid for mid, info in sorted(others.items(), reverse=True) if mid != me["id"]}
    slot = me["slot"]
    if slot is None or (slot in taken and taken[slot] < me["id"]):
        free = [n for n in range(store.SYNC_SLOTS) if n not in taken]
        if not free:
            raise ValueError(f"{store.SYNC_SLOTS} machines already share this folder; remove one from machines/")
        slot = free[0]
        put(store.db, "slot", str(slot))
    me["slot"] = slot
    return slot


# ------------------------------------------------------------------ projects

def _slug(text: str) -> str:
    return re.sub(r"[^0-9a-z]+", "-", text.lower()).strip("-")[:60]


def project_id(key: str) -> str:
    """A name for the project that is the same wherever it is checked out."""
    if key.startswith("sync:"):
        return key[5:]
    if os.path.isdir(key):
        roots = projects.git(["rev-list", "--max-parents=0", "HEAD"], key)
        if roots:
            return "git-" + min(roots.split())[:40]
        # Not a repository: the folder and the one above it, so C:\Dev is the same project on both machines
        # and two unrelated folders named "src" are not.
        head, tail = os.path.split(key.rstrip("\\/"))
        return "dir-" + (_slug(os.path.basename(head) + "-" + tail) or "root")
    return "gone-" + hashlib.sha256(key.encode("utf-8", "replace")).hexdigest()[:16]


def _canonical(key: str) -> bool:
    try:
        return projects.resolve(key).key == key
    except (OSError, ValueError):
        return False


def project_ids(store: Store, refresh: bool = False) -> dict[str, str]:
    """Every project key with records here -> its project id."""
    db = store.db
    keys: set[str] = set()
    for table in ("notes", "tasks", "messages"):
        keys |= {row[0] for row in db.execute(f"SELECT DISTINCT project FROM {table}") if row[0]}
    keys.discard("*")
    cache = get_json(db, "pids", {})
    said = {key: pid for pid, key in get_json(db, "map", {}).items()}  # the user's word beats a guess
    out: dict[str, str] = {}
    fresh = []
    for key in sorted(keys):
        if key.startswith("sync:"):
            continue
        pid = said.get(key) or (None if refresh else cache.get(key))
        if isinstance(pid, str) and pid:
            out[key] = pid
        else:
            fresh.append(key)
    used = set(out.values())
    groups: dict[str, list[str]] = {}
    for key in fresh:
        pid, before = project_id(key), cache.get(key)
        if isinstance(before, str) and (before == pid or before.startswith(pid + "-")) and before not in used:
            out[key] = before  # what it was called last time: the other machines know it by that
            used.add(before)
        else:
            groups.setdefault(pid, []).append(key)
    for pid, members in sorted(groups.items()):
        # Two keys for one repository: a second clone, or an old path that still opens (a junction left
        # by a move). The folder that resolves to itself and holds the most records is the project; the
        # other is a project of its own.
        if len(members) > 1:
            size = {k: sum(db.execute(f"SELECT count(*) FROM {t} WHERE project=?", (k,)).fetchone()[0]
                           for t in ("notes", "tasks")) for k in members}
            members.sort(key=lambda k: (not _canonical(k), -size[k], k))
        for key in members:
            final = pid if pid not in used else f"{pid}-{hashlib.sha256(key.encode('utf-8', 'replace')).hexdigest()[:8]}"
            used.add(final)
            out[key] = final
    if out != {k: v for k, v in cache.items() if k in out} or len(cache) != len(out):
        put_json(db, "pids", out)
    for key in sorted(keys):
        if key.startswith("sync:"):
            out[key] = key[5:]
    return out


def _reachable(path) -> bool:
    """Is this path, as another machine wrote it, a folder here too? (Same layout on both machines.)"""
    return isinstance(path, str) and os.path.isabs(path) and os.path.isdir(path)


def known(store: Store, here: Optional[Project] = None, refresh: bool = False) -> dict[str, str]:
    """project_ids, plus the folder this command runs in: it may be a project that has no record here yet
    but has some waiting from another machine."""
    ids = project_ids(store, refresh)
    if (here is not None and here.key not in ids and here.key != "*" and not here.key.startswith("sync:")
            and os.path.isdir(here.key)):
        pid = project_id(here.key)
        if pid not in set(ids.values()) - {p for k, p in ids.items() if k.startswith("sync:")}:
            ids[here.key] = pid
    return ids


def adopt(store: Store, ids: dict[str, str]) -> list[dict]:
    """Records that waited under `sync:<project id>` move to the project's real key once it is known."""
    moved = []
    for key, pid in sorted(ids.items()):
        parked = "sync:" + pid
        if key.startswith("sync:") or parked not in ids:
            continue
        with write_transaction(store.db):
            moved.append(relocate.move(store.db, parked, key))
    return moved


def _resolve(store: Store, pid: str, theirs: dict, mine: dict[str, str], here: Optional[Project]) -> str:
    manual = get_json(store.db, "map", {}).get(pid)
    if isinstance(manual, str) and manual:
        return manual
    if pid in mine:
        return mine[pid]
    if here is not None and here.key not in mine.values() and os.path.isdir(here.key) and project_id(here.key) == pid:
        return here.key
    path = theirs.get("key") if isinstance(theirs, dict) else None
    if _reachable(path):
        try:
            key = projects.resolve(path).key
        except OSError:
            key = ""
        if key and key not in mine.values() and project_id(key) == pid:
            return key
    return "sync:" + pid


def _project(key: str, name: str, fallback_root: str) -> Project:
    if key.startswith("sync:") or not os.path.isdir(key):
        return Project(root=fallback_root, key=key, name=name or key, is_git=False)
    return Project(root=key, key=key, name=os.path.basename(key.rstrip("\\/")) or key, is_git=False)


def set_map(store: Store, pid: str, path: str) -> dict[str, Any]:
    """The user says which folder here is project `pid`; records waiting for it move there now."""
    if not os.path.isdir(path):
        raise ValueError(f"{path} is not a folder on this machine")
    key = projects.resolve(path).key
    mapping = get_json(store.db, "map", {})
    mapping[pid] = key
    put_json(store.db, "map", mapping)
    parked = "sync:" + pid
    moved = None
    if parked in project_ids(store):
        with write_transaction(store.db):
            moved = relocate.move(store.db, parked, key)
    return {"pid": pid, "key": key, "moved": moved}


# ------------------------------------------------------------------ writing this machine's folder

def _dump(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=1, sort_keys=True) + "\n"


def _put(path: str, payload: dict) -> bool:
    """Write the file unless it already says this. A carrier then moves only what changed."""
    try:
        with open(path, "r", encoding="utf-8", newline="") as f:
            if f.read() == _dump(payload):
                return False
    except (OSError, ValueError):
        pass
    os.makedirs(os.path.dirname(path), exist_ok=True)
    sync._write_json(path, payload)
    return True


def _name(uid: str) -> str:
    return sync._safe(uid) + ".json"


def task_payload(db, row, name: str) -> dict[str, Any]:
    payload = {field: row[field] for field in (
        "uid", "title", "criterion", "owner", "status", "blocker", "report_evidence", "verification_evidence",
        "reporter", "verifier", "created_by", "created_at", "updated_at", "reported_at", "verified_at",
        "drop_reason", "dropper")}
    payload["id"] = row["id"]
    if row["parent_id"]:
        parent = db.execute("SELECT uid FROM tasks WHERE id=? AND project=?",
                            (row["parent_id"], row["project"])).fetchone()
        if parent and parent["uid"]:
            payload["parent_uid"] = parent["uid"]
    payload["events"] = [
        {"uid": e["uid"], "actor": e["actor"], "action": e["action"], "detail": e["detail"],
         "created_at": e["created_at"]}
        for e in db.execute("SELECT * FROM task_events WHERE project=? AND task_id=? ORDER BY id",
                            (row["project"], row["id"])) if e["uid"]]
    payload["project"] = name
    payload["format"] = FORMAT
    return payload


def _team_payload(db, key: str) -> Optional[dict]:
    try:
        roles = [{"role": r[0], "agent": r[1], "model": r[2], "does": r[3], "updated": r[4]} for r in db.execute(
            "SELECT role, agent, model, does, updated FROM team_roles WHERE project=? ORDER BY role", (key,))]
        tasks = [{"task_uid": r[0], "role": r[1]} for r in db.execute(
            "SELECT t.uid, r.role FROM team_task_roles r JOIN tasks t ON t.id=r.task AND t.project=r.project "
            "WHERE r.project=? AND t.uid IS NOT NULL ORDER BY t.uid", (key,))]
        guides = [{"role": r[0], "note_uid": r[1]} for r in db.execute(
            "SELECT g.role, n.uid FROM team_role_guides g JOIN notes n ON n.id=g.note AND n.project=g.project "
            "WHERE g.project=? AND n.uid IS NOT NULL ORDER BY g.role", (key,))]
    except sqlite3.OperationalError:
        return None
    if not (roles or tasks or guides):
        return None
    return {"roles": roles, "tasks": tasks, "guides": guides, "format": FORMAT}


def export(store: Store, directory: str, me: dict, ids: dict[str, str], since: float = 0.0,
           messages: bool = False) -> dict[str, Any]:
    """Write what changed since `since` (everything when 0) into this machine's folder."""
    db = store.db
    base = os.path.join(directory, me["id"])
    if os.path.islink(base):
        raise ValueError("refusing to write through a symlinked machine folder")
    names = get_json(db, "names", {})
    report: dict[str, Any] = {"notes": 0, "tasks": 0, "messages": 0, "summaries": 0, "written": 0, "withheld": []}
    listed = {}

    def record(kind: str, folder: str, uid: str, payload: dict, title: str) -> None:
        if _SECRET.search(json.dumps(payload, ensure_ascii=False)):
            report["withheld"].append({"kind": kind, "id": payload.get("id"), "title": title[:80]})
            return
        report[kind] += 1
        report["written"] += _put(os.path.join(folder, kind, _name(uid)), payload)

    for key, pid in sorted(ids.items()):
        folder = os.path.join(base, "projects", sync._safe(pid))
        name = names.get(pid) if key.startswith("sync:") else os.path.basename(key.rstrip("\\/"))
        name = name or pid
        listed[pid] = {"key": key, "name": name}
        # A note that was replaced is not itself edited: it changes when its replacement is written.
        for row in db.execute("SELECT * FROM notes WHERE project=? AND (COALESCE(updated_at, created_at, 0)>=? "
                              "OR superseded_by IN (SELECT id FROM notes WHERE project=? AND created_at>=?))",
                              (key, since, key, since)).fetchall():
            if row["uid"]:
                record("notes", folder, row["uid"], sync.note_payload(store, row, name), row["title"] or "")
        for row in db.execute(
                "SELECT * FROM tasks WHERE project=? AND (updated_at>=? OR id IN "
                "(SELECT task_id FROM task_events WHERE project=? AND created_at>=?))",
                (key, since, key, since)).fetchall():
            if row["uid"]:
                record("tasks", folder, row["uid"], task_payload(db, row, name), row["title"])
        if messages:
            for row in db.execute("SELECT * FROM messages WHERE project=? AND created_at>=?", (key, since)).fetchall():
                if not row["uid"]:
                    continue
                payload = {"uid": row["uid"], "id": row["id"], "sender": row["sender"],
                           "recipient": row["recipient"], "body": row["body"], "created_at": row["created_at"],
                           "origin": row["origin"] or me["id"], "project": name, "format": FORMAT}
                if row["reply_to"]:
                    parent = db.execute("SELECT uid FROM messages WHERE id=?", (row["reply_to"],)).fetchone()
                    if parent and parent["uid"]:
                        payload["reply_to_uid"] = parent["uid"]
                record("messages", folder, row["uid"], payload, (row["body"] or "")[:60])
        roster = _team_payload(db, key)
        if roster:
            report["written"] += _put(os.path.join(folder, "team.json"), roster)
        report["written"] += _put(os.path.join(folder, "project.json"), {"pid": pid, "name": name, "format": FORMAT})
    for row in db.execute("SELECT * FROM summaries WHERE COALESCE(created_at, 0)>=?", (since,)).fetchall():
        payload = {"sha": row["sha"], "summary": row["summary"], "author": row["author"],
                   "created_at": row["created_at"], "symbols": row["symbols"], "format": FORMAT}
        if re.fullmatch(r"[0-9a-fA-F]{64}", row["sha"] or "") and not _SECRET.search(row["summary"] or ""):
            report["summaries"] += 1
            report["written"] += _put(os.path.join(base, "summaries", _name(row["sha"])), payload)
    lines = [{"text": r["text"], "status": r["status"], "author": r["author"], "created": r["created"]}
             for r in profile.rows(db) if r["status"] in ("approved", "proposed")]
    if lines:
        report["written"] += _put(os.path.join(base, "profile.json"), {"lines": lines, "format": FORMAT})
    _put(os.path.join(directory, "machines", me["id"] + ".json"), {
        "id": me["id"], "name": me["name"], "host": me["host"], "slot": me["slot"], "memdex": __version__,
        "schema": SCHEMA_VERSION, "format": FORMAT, "messages": bool(messages), "projects": listed})
    return report


# ------------------------------------------------------------------ reading the other machines' folders

def _free_id(db, table: str, wanted) -> Optional[int]:
    if type(wanted) is not int or not 0 < wanted < 2**62:
        return None
    return None if db.execute(f"SELECT 1 FROM {table} WHERE id=?", (wanted,)).fetchone() else wanted


def merge_tasks(store: Store, project: Project, folder: str, source: str = "another machine",
                now: Optional[float] = None) -> dict[str, Any]:
    """Apply the tasks under `folder/tasks`. History is the union of both sides; the task itself is the
    later of the two, and a task both sides changed is reported and says so in its own history."""
    db = store.db
    now = now or time.time()
    report: dict[str, Any] = {"added": 0, "updated": 0, "unchanged": 0, "invalid": 0, "skipped": 0,
                              "conflicts": [], "renumbered": []}
    parents, orphans = [], []
    text, stamp, number = sync._text, sync._timestamp, sync._optional_number
    with write_transaction(db):
        for payload in sync._load(folder, "tasks"):
            uid = payload.get("uid")
            title = " ".join(text(payload.get("title"), limit=400).split())[:200]
            criterion = text(payload.get("criterion"), limit=2000).strip()
            status = payload.get("status")
            if not isinstance(uid, str) or not _UID.fullmatch(uid):
                continue
            if not title or not criterion or status not in TASK_STATES:
                report["invalid"] += 1
                continue
            created_at = stamp(payload.get("created_at"), now)
            updated_at = stamp(payload.get("updated_at"), created_at)
            values = {name: text(payload.get(name), limit=limit) for name, limit in TASK_TEXT}
            values.update(title=title, criterion=criterion, status=status, updated_at=updated_at,
                          reported_at=number(payload.get("reported_at")), verified_at=number(payload.get("verified_at")))
            raw = payload.get("events")
            events = [e for e in (raw if isinstance(raw, list) else [])[:2000]
                      if isinstance(e, dict) and isinstance(e.get("uid"), str) and _UID.fullmatch(e["uid"])
                      and isinstance(e.get("action"), str) and e["action"]]
            existing = db.execute("SELECT * FROM tasks WHERE uid=?", (uid,)).fetchone()
            if existing is not None and existing["project"] != project.key:
                report["skipped"] += 1
                continue
            if existing is None:
                wanted = payload.get("id")
                free = _free_id(db, "tasks", wanted)
                columns = ["project", "created_by", "created_at", "uid"] + list(values)
                row = [project.key, text(payload.get("created_by"), "unknown", 120) or "unknown", created_at, uid]
                cur = db.execute(
                    f"INSERT INTO tasks(id,{','.join(columns)}) VALUES("
                    f"{'?' if free else store._new_id('tasks')},{','.join('?' * len(columns))})",
                    ([free] if free else []) + row + list(values.values()))
                task_id, local = int(cur.lastrowid), set()
                report["added"] += 1
                if type(wanted) is int and wanted != task_id:
                    report["renumbered"].append({"uid": uid, "title": title, "was": wanted, "now": task_id})
            else:
                task_id = existing["id"]
                local = {r[0] for r in db.execute("SELECT uid FROM task_events WHERE project=? AND task_id=?",
                                                  (project.key, task_id))}
            fresh = [e for e in events if e["uid"] not in local
                     and not db.execute("SELECT 1 FROM task_events WHERE uid=?", (e["uid"],)).fetchone()]
            for e in fresh:
                db.execute("INSERT INTO task_events(project,task_id,actor,action,detail,created_at,uid) "
                           "VALUES(?,?,?,?,?,?,?)",
                           (project.key, task_id, text(e.get("actor"), "unknown", 120), e["action"][:60],
                            text(e.get("detail"), limit=8000), stamp(e.get("created_at"), created_at), e["uid"]))
            if existing is not None:
                both = bool(fresh) and bool(local - {e["uid"] for e in events})
                mine = float(existing["updated_at"] or 0)
                if both and updated_at != mine:
                    # Said once, where it is first seen; the line travels with the task's history.
                    kept = "incoming" if updated_at > mine else "local"
                    report["conflicts"].append({"id": task_id, "title": title, "kept": kept})
                    db.execute("INSERT INTO task_events(project,task_id,actor,action,detail,created_at,uid) "
                               "VALUES(?,?,'memdex-sync','sync_conflict',?,?,?)",
                               (project.key, task_id, "changed on two machines; the later state was kept ("
                                + (f"from {source}" if kept == "incoming" else f"this machine's, not {source}'s")
                                + ")", now, uuid.uuid4().hex))
                if updated_at > mine:
                    db.execute(f"UPDATE tasks SET {','.join(name + '=?' for name in values)} WHERE id=?",
                               list(values.values()) + [task_id])
                    report["updated"] += 1
                else:
                    report["unchanged"] += 1
                    if existing["parent_id"] is None and isinstance(payload.get("parent_uid"), str):
                        # It arrived before its parent did (a carrier copies files in any order).
                        orphans.append((task_id, payload["parent_uid"]))
                    continue
            if isinstance(payload.get("parent_uid"), str):
                parents.append((task_id, payload["parent_uid"]))
        for task_id, parent_uid in parents + orphans:
            parent = db.execute("SELECT id FROM tasks WHERE uid=? AND project=?", (parent_uid, project.key)).fetchone()
            if parent and parent["id"] != task_id:
                db.execute("UPDATE tasks SET parent_id=? WHERE id=? AND project=?", (parent["id"], task_id, project.key))
    return report


def merge_messages(store: Store, project: Project, folder: str, me: dict, source: str) -> dict[str, Any]:
    """Add the messages under `folder/messages` as a record. They are addressed to `sync:<machine>`, which
    is no session here, so no inbox shows them and nothing is woken by them; search and the board do."""
    db = store.db
    report: dict[str, Any] = {"added": 0, "renumbered": []}
    links = []
    with write_transaction(db):
        for payload in sync._load(folder, "messages"):
            uid, body = payload.get("uid"), payload.get("body")
            origin = payload.get("origin") if isinstance(payload.get("origin"), str) else source
            if (not isinstance(uid, str) or not _UID.fullmatch(uid) or not isinstance(body, str) or not body.strip()
                    or not _UID.fullmatch(origin) or origin == me["id"]
                    or db.execute("SELECT 1 FROM messages WHERE uid=?", (uid,)).fetchone()):
                continue
            wanted = payload.get("id")
            free = _free_id(db, "messages", wanted)
            recipient = payload.get("recipient")
            cur = db.execute(
                "INSERT INTO messages(id,project,sender,recipient,body,created_at,recipient_route,uid,origin) "
                f"VALUES({'?' if free else store._new_id('messages')},?,?,?,?,?,?,?,?)",
                ([free] if free else []) + [
                    project.key, sync._text(payload.get("sender"), "unknown", 200) or "unknown",
                    recipient[:200] if isinstance(recipient, str) else None, body[:100_000],
                    sync._timestamp(payload.get("created_at"), time.time()), "sync:" + origin[:12], uid, origin])
            report["added"] += 1
            if type(wanted) is int and wanted != cur.lastrowid:
                report["renumbered"].append({"uid": uid, "was": wanted, "now": cur.lastrowid})
            if isinstance(payload.get("reply_to_uid"), str):
                links.append((cur.lastrowid, payload["reply_to_uid"]))
        for message_id, parent_uid in links:
            parent = db.execute("SELECT id FROM messages WHERE uid=? AND project=?", (parent_uid, project.key)).fetchone()
            if parent and parent["id"] != message_id:
                db.execute("UPDATE messages SET reply_to=? WHERE id=?", (parent["id"], message_id))
    return report


def merge_team(store: Store, project: Project, folder: str) -> int:
    """Seats: the later edit of a seat wins; which task or guide note a seat has is only ever filled in."""
    data = _read(os.path.join(folder, "team.json"))
    if not data:
        return 0
    db = store.db
    db.executescript(team._SCHEMA)
    changed = 0
    with write_transaction(db):
        for r in data.get("roles") if isinstance(data.get("roles"), list) else []:
            if not isinstance(r, dict):
                continue
            role, agent, model = r.get("role"), r.get("agent"), r.get("model") or ""
            updated = sync._timestamp(r.get("updated"), 0.0)
            if not (isinstance(role, str) and team.ROLE.fullmatch(role) and isinstance(agent, str)
                    and team.AGENT.fullmatch(agent) and isinstance(model, str)
                    and (not model or team.MODEL.fullmatch(model))):
                continue
            have = db.execute("SELECT updated FROM team_roles WHERE project=? AND role=?", (project.key, role)).fetchone()
            if have is None or updated > float(have[0] or 0):
                db.execute("INSERT OR REPLACE INTO team_roles(project, role, agent, model, does, updated) "
                           "VALUES(?,?,?,?,?,?)", (project.key, role, agent, model,
                                                   sync._text(r.get("does"), limit=160), updated))
                changed += 1
        for kind, table, column, source in (("tasks", "team_task_roles", "task", "tasks"),
                                            ("guides", "team_role_guides", "note", "notes")):
            for r in data.get(kind) if isinstance(data.get(kind), list) else []:
                uid = r.get("task_uid" if kind == "tasks" else "note_uid") if isinstance(r, dict) else None
                role = r.get("role") if isinstance(r, dict) else None
                if not (isinstance(uid, str) and isinstance(role, str) and team.ROLE.fullmatch(role)):
                    continue
                row = db.execute(f"SELECT id FROM {source} WHERE uid=? AND project=?", (uid, project.key)).fetchone()
                if row:
                    order = "project, task, role" if kind == "tasks" else "project, role, note"
                    args = (project.key, row[0], role) if kind == "tasks" else (project.key, role, row[0])
                    changed += db.execute(f"INSERT OR IGNORE INTO {table}({order}) VALUES(?,?,?)", args).rowcount
    return changed


def merge_profile(store: Store, folder: str, source: str) -> int:
    """Lines about the user that another machine holds arrive as proposals: the user approves them here
    too. A line is offered once; removing it here does not bring it back on the next sync."""
    data = _read(os.path.join(folder, "profile.json"))
    lines = data.get("lines") if data else None
    if not isinstance(lines, list):
        return 0
    db = store.db
    db.execute(profile._SCHEMA)
    offered = set(get_json(db, "profile_offered", []))
    have = {r["text"] for r in profile.rows(db)}
    waiting = sum(1 for r in profile.rows(db) if r["status"] == "proposed")
    added = 0
    now = time.time()
    for line in lines[:100]:
        body = line.get("text") if isinstance(line, dict) else None
        if not isinstance(body, str) or not body.strip() or len(body) > profile.MAX_TEXT:
            continue
        mark = hashlib.sha256(body.encode("utf-8", "replace")).hexdigest()[:16]
        if body in have or mark in offered:
            offered.add(mark)
            continue
        if waiting >= profile.MAX_PROPOSED:
            break
        db.execute("INSERT INTO user_profile(text, status, author, created, updated) VALUES(?,?,?,?,?)",
                   (body, "proposed", f"sync from {source}"[:80], now, now))
        offered.add(mark)
        waiting += 1
        added += 1
    db.commit()
    put_json(db, "profile_offered", sorted(offered))
    return added


def _signature(folder: str) -> list:
    """Count, newest change and total size of a project folder's files, without reading one."""
    out = []
    for kind in KINDS + ("",):
        count = newest = size = 0
        try:
            with os.scandir(os.path.join(folder, kind) if kind else folder) as entries:
                for entry in entries:
                    if entry.name.endswith(".json") and entry.is_file(follow_symlinks=False):
                        info = entry.stat(follow_symlinks=False)
                        count, newest, size = count + 1, max(newest, info.st_mtime_ns), size + info.st_size
        except OSError:
            pass
        out.append([count, newest, size])
    return out


def _others(directory: str, me: dict):
    for mid, info in sorted(machines(directory).items()):
        root = os.path.join(directory, mid)
        if mid != me["id"] and os.path.isdir(root) and not os.path.islink(root):
            yield mid, info, root


def _project_folders(root: str):
    base = os.path.join(root, "projects")
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return
    for name in names[:5000]:
        folder = os.path.join(base, name)
        meta = _read(os.path.join(folder, "project.json"))
        pid = meta.get("pid") if meta else None
        if isinstance(pid, str) and pid and sync._safe(pid) == name and not os.path.islink(folder):
            yield pid, meta, folder


def import_(store: Store, directory: str, me: dict, ids: dict[str, str], here: Optional[Project] = None,
            messages: bool = False, full: bool = True) -> dict[str, Any]:
    """Apply every other machine's folder. `full` reads everything; otherwise a project folder whose files
    have not changed since it was last applied is passed over."""
    db = store.db
    mine = {pid: key for key, pid in ids.items() if not key.startswith("sync:")}
    seen = get_json(db, "seen", {})
    names = get_json(db, "names", {})
    report: dict[str, Any] = {"notes": 0, "tasks": 0, "messages": 0, "summaries": 0, "profile": 0, "updated": 0,
                              "conflicts": [], "renumbered": [], "parked": {}, "adopted": [], "newer": [],
                              "machines": []}
    for mid, info, root in _others(directory, me):
        source = sync._text(info.get("name"), mid[:8], 80) or mid[:8]
        if type(info.get("format")) is int and info["format"] > FORMAT:
            report["newer"].append(source)
            continue
        report["machines"].append(source)
        listed = info.get("projects") if isinstance(info.get("projects"), dict) else {}
        for pid, meta, folder in _project_folders(root):
            mark, tag = _signature(folder), f"{mid}/{pid}"
            if not full and seen.get(tag) == mark:
                continue
            key = _resolve(store, pid, listed.get(pid), mine, here)
            parked = "sync:" + pid
            if key != parked:
                mine[pid] = key
                if db.execute("SELECT 1 FROM notes WHERE project=? UNION SELECT 1 FROM tasks WHERE project=? "
                              "UNION SELECT 1 FROM messages WHERE project=? LIMIT 1", (parked,) * 3).fetchone():
                    with write_transaction(db):
                        report["adopted"].append(relocate.move(db, parked, key))
            name = sync._text(meta.get("name"), pid, 120) or pid
            project = _project(key, name, folder)
            notes = sync.merge_notes(store, project, folder, keep_ids=True)
            tasks = merge_tasks(store, project, folder, source)
            mail = merge_messages(store, project, folder, me, mid) if messages else {"added": 0, "renumbered": []}
            merge_team(store, project, folder)
            arrived = notes["added"] + tasks["added"] + mail["added"]
            report["notes"] += notes["added"]
            report["tasks"] += tasks["added"]
            report["messages"] += mail["added"]
            report["updated"] += notes["updated"] + tasks["updated"]
            report["conflicts"] += [dict(c, project=name) for c in notes["conflicts"] + tasks["conflicts"]]
            for kind, rows in (("note", notes), ("task", tasks), ("message", mail)):
                report["renumbered"] += [dict(r, kind=kind, project=name) for r in rows["renumbered"]]
            if key == parked:
                names[pid] = name
                if arrived:  # said when they arrive; `memdex sync --status` lists all that wait
                    report["parked"][pid] = name
            seen[tag] = mark
        report["summaries"] += sync.merge_summaries(store, root)
        report["profile"] += merge_profile(store, root, source)
    put_json(db, "seen", seen)
    put_json(db, "names", names)
    return report


def preview(store: Store, directory: str, here: Optional[Project] = None) -> list[dict[str, Any]]:
    """What a sync would bring in, per project, without changing the database or the folder."""
    db = store.db
    mid = get(db, "machine_id") or ""
    me = {"id": mid}
    ids = project_ids(store) if mid else {}
    mine = {pid: key for key, pid in ids.items() if not key.startswith("sync:")}
    rows = []
    for other, info, root in _others(directory, me):
        listed = info.get("projects") if isinstance(info.get("projects"), dict) else {}
        for pid, meta, folder in _project_folders(root):
            new = {}
            for kind in KINDS:
                try:
                    names = [n[:-5] for n in os.listdir(os.path.join(folder, kind)) if n.endswith(".json")]
                except OSError:
                    names = []
                new[kind] = sum(1 for uid in names
                                if not db.execute(f"SELECT 1 FROM {kind} WHERE uid=?", (uid,)).fetchone())
            if any(new.values()):
                rows.append({"machine": info.get("name") or other[:8], "project": meta.get("name") or pid,
                             "pid": pid, "into": _resolve(store, pid, listed.get(pid), mine, here), **new})
    return rows


# ------------------------------------------------------------------ one sync

def run(store: Store, directory: str, here: Optional[Project] = None, full: bool = True,
        do_export: bool = True, do_import: bool = True, host: Optional[str] = None,
        backup: bool = True) -> dict[str, Any]:
    """Bring in what the other machines wrote, then write this machine's own changes."""
    db = store.db
    directory = os.path.abspath(directory)
    if os.path.islink(directory) or os.path.islink(os.path.join(directory, "machines")):
        raise ValueError("refusing to sync through a symlinked folder")
    os.makedirs(os.path.join(directory, "machines"), exist_ok=True)
    started = time.time()
    store.ensure_sync_uids()
    me = identity(store, host)
    claim_slot(store, me, machines(directory))
    ids = known(store, here, refresh=full)
    report: dict[str, Any] = {"machine": me, "directory": directory, "adopted": adopt(store, ids)}
    if report["adopted"]:
        ids = known(store, here)
    messages = get(db, "messages") == "1"
    if do_import:
        met = set(get_json(db, "contacts", []))
        new = [mid for mid, _, _ in _others(directory, me) if mid not in met]
        if new and backup and store.path != ":memory:":
            # The first time another machine's records come in, keep what the database was before them.
            report["backup"] = backup_database(store.path)["path"]
        report["imported"] = import_(store, directory, me, ids, here, messages, full)
        put_json(db, "contacts", sorted(met | set(new)))
        ids = known(store, here)
    if do_export:
        since = 0.0 if full else float(get(db, "exported_at") or 0)
        report["exported"] = export(store, directory, me, ids, since, messages)
        put(db, "exported_at", repr(started - 5))
    put(db, "synced_at", repr(time.time()))
    return report


def summary(report: dict[str, Any]) -> str:
    """One line for a brief or a hook: what arrived, or nothing when nothing did."""
    got = report.get("imported") or {}
    parts = [f"{got[kind]} {kind[:-1]}(s)" for kind in ("notes", "tasks", "messages") if got.get(kind)]
    if got.get("updated"):
        parts.append(f"{got['updated']} update(s)")
    if not parts:
        return ""
    line = "sync: " + ", ".join(parts) + " arrived from " + ", ".join(got.get("machines") or ["another machine"])
    if got.get("conflicts"):
        line += f"; {len(got['conflicts'])} changed on both sides (memdex sync --status)"
    return line


def auto(store: Store, here: Optional[Project] = None, every: float = AUTO_EVERY,
         now: Optional[float] = None) -> str:
    """Sync when a folder is set and the last automatic sync is older than `every`. Never raises: a brief
    or a session end must not fail because a shared folder is missing or half copied."""
    try:
        db = store.db
        directory = get(db, "directory")
        if not directory or get(db, "auto") == "0" or not os.path.isdir(directory):
            return ""
        now = now or time.time()
        if now - float(get(db, "auto_at") or 0) < every:
            return ""
        put(db, "auto_at", repr(now))
        return summary(run(store, directory, here=here, full=False))
    except Exception:  # noqa: BLE001 - see the docstring
        return ""


def status(store: Store) -> dict[str, Any]:
    db = store.db
    directory = get(db, "directory")
    ids = project_ids(store) if get(db, "machine_id") else {}
    names = get_json(db, "names", {})
    parked = []
    for key, pid in sorted(ids.items()):
        if key.startswith("sync:"):
            count = sum(db.execute(f"SELECT count(*) FROM {t} WHERE project=?", (key,)).fetchone()[0]
                        for t in ("notes", "tasks"))
            parked.append({"pid": pid, "name": names.get(pid) or pid, "records": count})
    return {"directory": directory, "machine_id": get(db, "machine_id"), "name": get(db, "name") or get(db, "hostname"),
            "slot": store.sync_slot(), "auto": get(db, "auto") != "0", "messages": get(db, "messages") == "1",
            "synced_at": float(get(db, "synced_at") or 0), "parked": parked, "map": get_json(db, "map", {}),
            "machines": [{"id": mid, "name": info.get("name"), "slot": info.get("slot"),
                          "memdex": info.get("memdex"), "projects": len(info.get("projects") or {})}
                         for mid, info in sorted(machines(directory).items())] if directory else []}
