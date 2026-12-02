"""Rule-based note checks: find memory that is probably wrong or dead, report, change nothing.

CAO ships `cao memory lint` with an LLM-backed `heal`; memdex keeps the lint and drops the heal.
Every rule here is mechanical — a path that no longer exists, a note nobody ever read, two notes
whose words point in opposite directions — because deciding what is *true* means reading the code,
and that is the agent's or the human's job. The output names the notes and stops.

Three rules:
- dangling: an active note cites a file that is gone from disk (not merely changed; the existing
  "⚠ changed since" staleness marks cover that).
- unused: a note older than `days` that no session ever used, confirmed or pinned.
- contradictions: the cue-based detector from `memdex digest`, unchanged.
"""
from __future__ import annotations

import json
import os
import time
from typing import Any

from . import digest
from .project import Project
from .store import Store

UNUSED_DAYS = 90
MAX_ROWS = 500


def _cited_paths(note) -> list[str]:
    try:
        return [str(r["path"]) for r in json.loads(note["refs"] or "[]") if r.get("path")]
    except (json.JSONDecodeError, TypeError, KeyError):
        return []


def run(store: Store, project: Project, days: int = UNUSED_DAYS, limit: int = 8) -> dict[str, Any]:
    """One read-only pass; the result is a report, never a change."""
    days = max(1, int(days))
    now = time.time()
    rows = store.list_notes(project, None, MAX_ROWS, include_cold=True)
    dangling = []
    unused = []
    for note in rows:
        gone = [p for p in _cited_paths(note)
                if not os.path.exists(os.path.join(project.root, p))]
        if gone:
            dangling.append({"id": note["id"], "kind": note["kind"], "title": note["title"],
                             "missing": sorted(gone)})
        never_used = not note["use_count"] and not note["confirm_count"] and not note["pinned"]
        if (never_used and note["kind"] != "handoff"
                and now - (note["created_at"] or now) > days * 86400):
            unused.append({"id": note["id"], "kind": note["kind"], "title": note["title"],
                           "age_days": int((now - note["created_at"]) // 86400)})
    return {
        "checked": len(rows),
        "dangling": dangling,
        "unused": unused,
        "unused_days": days,
        "contradictions": digest.contradictions(store, project, limit=limit),
    }


def render(result: dict[str, Any]) -> str:
    lines = [f"lint: {result['checked']} active note(s) checked. Nothing was changed; "
             "fixing is a decision (note(id, 'archive'), supersedes=, or leave it)."]
    if result["dangling"]:
        lines.append(f"\nciting deleted files ({len(result['dangling'])}):")
        lines += [f"  #{n['id']} [{n['kind']}] {n['title']} — gone: {', '.join(n['missing'])}"
                  for n in result["dangling"]]
    if result["unused"]:
        lines.append(f"\nnever used in {result['unused_days']}+ days ({len(result['unused'])}):")
        lines += [f"  #{n['id']} [{n['kind']}] {n['title']} ({n['age_days']}d old)"
                  for n in result["unused"]]
    if result["contradictions"]:
        lines.append(f"\ncontradiction candidates ({len(result['contradictions'])}):")
        for c in result["contradictions"]:
            where = f" about {', '.join(c['shared'])}" if c.get("shared") else ""
            lines.append(f"  #{c['a']['id']} vs #{c['b']['id']} disagree on "
                         f"{', '.join(c['tokens'])}{where}")
    if len(lines) == 1:
        lines.append("no findings: refs resolve, notes are read, and the words agree.")
    return "\n".join(lines)
