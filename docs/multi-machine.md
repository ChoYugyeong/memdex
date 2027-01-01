# One memory on several machines

`memdex sync` shares notes, handoffs and tasks between the machines of one person. It does not talk to the
network: each machine writes its records as files into a folder, and something else carries that folder.
This page sets that up end to end, with [Syncthing](https://syncthing.net) as the carrier because it needs
no server and no account. A shared drive or any other folder copier works the same way; skip to step 3.

What travels, what stays local, and the known limits are in [LIMITS.md](LIMITS.md#1-nothing-is-shared-between-machines).
Agents get the same procedure as a skill: [`skills/memdex-link`](../skills/memdex-link/SKILL.md).

## 1. memdex on every machine

```
pip install -U memdex-mcp
memdex --version        # 0.9.0 or later
```

A machine started from a copy of another machine's `~/.memdex/memdex.db` keeps the old machine's paths.
Run `memdex relocate` there first.

## 2. A folder the carrier keeps equal

Pick an empty folder on each machine (the paths may differ), for example `C:\memdex-shared` or
`~/memdex-shared`.

**Windows.** [`link-syncthing.ps1`](../skills/memdex-link/scripts/link-syncthing.ps1) installs Syncthing with
winget when it is missing, keeps its configuration in `%LOCALAPPDATA%\memdex-link\syncthing`, registers a
logon task, and adds the folder. Add `-DryRun` to see the steps without changing anything.

```powershell
# on each machine: prints that machine's device id
powershell -NoProfile -ExecutionPolicy Bypass -File link-syncthing.ps1 -SharedFolder C:\memdex-shared
# on each machine again, with the other machine's id
powershell -NoProfile -ExecutionPolicy Bypass -File link-syncthing.ps1 -SharedFolder C:\memdex-shared -PeerId <id> -PeerName laptop
```

**macOS and Linux.** Install Syncthing from your package manager and let it run as a user service, then:

```
syncthing device-id                                   # note it; the other machine needs it
syncthing cli config folders add --id memdex-sync --label "memdex sync" \
    --path ~/memdex-shared --type sendreceive --ignore-delete --fswatcher-enabled
syncthing cli config devices add --device-id <other machine's id> --name laptop
syncthing cli config folders memdex-sync devices add --device-id <other machine's id>
```

The folder id (`memdex-sync`) must be the same on every machine. `--ignore-delete` means a file removed on
one machine is not removed on the others, so a mistake on one machine cannot empty the rest. The status
page is `http://127.0.0.1:8384`.

## 3. Sync

```
memdex sync C:\memdex-shared --name desktop           # first machine
memdex sync C:\memdex-shared --name laptop --dry-run  # second machine, once the files have arrived
memdex sync C:\memdex-shared --name laptop
```

The folder is remembered after the first run. From then on a sync runs by itself when an agent opens a
brief (at most every ten minutes) and when a Claude Code session ends; `memdex sync` with no arguments
runs one now and `memdex sync --status` shows the machines and anything waiting.

A project is matched by its first commit, so the same repository can sit at different paths. Records of a
project this machine has no folder for wait until the folder exists, or until you name it with
`memdex sync --map <id> <path>`.

## Optional: Claude Code chat history

Claude Code keeps conversations and per-project memory as files under `~/.claude/projects`. The same
carrier can share that folder (`-ClaudeHistory` on the Windows script, or a second
`folders add --id claude-projects --path ~/.claude/projects` elsewhere). Three things to know:

- Conversations are filed by the working folder's path, so a conversation only continues on the other
  machine when the project sits at the same path there.
- Do not continue one conversation on two machines at once; the carrier keeps both versions as a
  `.sync-conflict` copy.
- The folder can be several gigabytes.

## What not to sync

Never point a carrier at `~/.memdex/memdex.db`. Copying an open SQLite file corrupts it, and locks, inbox
cursors and sessions are meant to stay per machine. The shared folder is plaintext: use a carrier you
trust, and see the credential check in [LIMITS.md](LIMITS.md#1-nothing-is-shared-between-machines).
