---
name: memdex-link
description: Connect one person's computers so AI work carries over between them - memdex notes, handoffs and tasks (memdex sync), Claude Code chat history, and messages between sessions on different machines. Use when the user mentions a laptop, another PC or a server, syncing history, "I switched computers and the history is gone", memdex sync, Syncthing, or when a brief shows a `sync:` line, a project "waiting for a folder", or a sync conflict. Covers first-time setup of a new machine, daily checks, and the common failures.
---

# memdex-link: several machines, one memory

Three separate links. Each has its own engine; this skill only fixes the order and the checks.

| What | Carried by | Check |
|---|---|---|
| memdex notes, handoffs, tasks | `memdex sync <shared folder>` plus a file carrier for that folder | `memdex sync --status` |
| Claude Code chat history and per-project memory (`~/.claude/projects`) | the file carrier alone | the carrier's own status page |
| Messages to a session on another machine | the agents' own cross-machine messaging; memdex only guards the send | `python -m memdex.reason_guard --trusted` |

The file carrier is anything that copies a folder between the machines: Syncthing (used in the examples,
no server, no account), a shared drive, a USB stick. memdex never opens a network connection for this.
Full walkthrough: `docs/multi-machine.md` in the memdex repository.

## Look first

1. `memdex sync --status`: the shared folder, the machines seen in it, the last sync, projects waiting for
   a folder.
2. Is the carrier running and up to date on both machines?
3. Confirm arrival on the **receiving** machine. "out: N" on the sending side only means the files were
   written to the folder.

## Connecting a new machine

You cannot reach the other machine. Give the user the commands one step at a time and read back what each
one printed before the next.

1. Both machines: memdex 0.9.0 or later (`pip install -U memdex-mcp`, check with `memdex --version`).
2. Both machines: set up the carrier for one folder, the same folder on every machine. With Syncthing on
   Windows, `scripts/link-syncthing.ps1` next to this file does it (see `docs/multi-machine.md` for the
   commands on macOS and Linux). Run it once without `-PeerId` to get the machine's device id, then on each
   machine again with the other machine's id.
3. First machine: `memdex sync <shared folder> --name <short name>`.
4. New machine, after the carrier has copied the files: `memdex sync <shared folder> --name <other name> --dry-run`,
   show the user what would arrive, then run it without `--dry-run`.
5. Messages between machines are the user's decision: trusting a machine (`reason_guard --trust`) lets
   sends reach it. Never add a trust yourself, and treat invite links like passwords.

A machine that was started from a copy of another machine's database keeps the old paths; run
`memdex relocate` before the first sync.

## Day to day

- A sync runs by itself at a brief (at most every ten minutes) and when a Claude Code session ends. The
  brief line `sync: ... arrived from <machine>` is the arrival notice.
- Before moving to the other machine: `memdex handoff`, then `memdex sync` once.
- Numbers (#412) are the same on every machine. Only a record reported as "is #N here (that number was
  taken)" has a different number on this machine.

## Common cases

| Symptom | What to do |
|---|---|
| `waiting for a folder: <name>` | This machine has no folder for that project. Create or clone it and open a brief there; or `memdex sync --map <id> <path>` when the path or name differs. |
| `changed on both sides` | The later state was kept. Read the task's `sync_conflict` history line and re-enter what was lost if it matters. |
| `not written, it looks like it holds a credential` | The note holds a token-shaped string. Remove the value from the note; it goes out at the next sync. Do not copy the value into the conversation. |
| another machine `runs a newer memdex` | Upgrade memdex here first. Its records are left alone until then. |
| nothing arrives | Check the carrier (both folders up to date, other machine switched on). It is rarely memdex. |
| stop the automatic runs | `memdex sync --auto off` (a manual run still works). |

## Do not

- Delete or move files inside the shared folder or `~/.claude/projects` by hand. If the carrier is set to
  not propagate deletions (the script does that), a cleanup has to be done on every machine, and only when
  the user asks for it.
- Rely on claims across machines. Locks, read positions and sessions are per machine, so the same file
  must not be edited on two machines at once.
- Turn on `--messages on` unasked. Synced messages are a record to read; they reach no inbox.
- Point the carrier at `~/.memdex/memdex.db`. Copying an open SQLite file corrupts it; `memdex sync` is
  the way records travel.
- Continue one Claude Code conversation on two machines at the same time; the carrier keeps both copies
  as a conflict file.
