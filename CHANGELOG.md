# Changelog

All notable changes to memdex are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow [SemVer](https://semver.org/).

## [Unreleased]

### Added
- **A task can be dropped.** `memdex task drop ID --reason "..."` (MCP: `tasks(action=drop)`) closes work
  that is no longer needed, with who dropped it and why, and without anyone claiming it was done. Until now
  the only way to close such a task was to report and verify it, which is a false record, so obsolete goals
  stayed open for months. A dropped task leaves the brief, the stale list and the open counts; it is never
  counted as checked (`1/2 leaf checks, 1 dropped`). Dropping a goal drops the open work under it and keeps
  what was checked; checked work cannot be dropped. `reopen` brings a dropped task back as todo, and new or
  reopened work under a dropped goal reopens the goal. The board and Studio show the state and its reason.
  - Several at once, after reading `memdex task stale`: `memdex task drop 28,57,84 --reason "..."`. Each is
    its own change; one that cannot be dropped is named and left alone, and the exit code says so.
  - An agent that still tries to start, report or verify a dropped task is told who dropped it and why, and
    that `reopen` is the way back, instead of a bare "cannot start a dropped task".
  - `memdex sync` carries the state, its reason and who dropped it to your other machines, and a reopen
    back. A machine still on 0.9.0 leaves its copy of such a task as it was until it updates.
- **A walkthrough and a skill for linking machines.** `docs/multi-machine.md` takes two machines from
  nothing to a working `memdex sync` with Syncthing as the folder carrier (a Windows script,
  `skills/memdex-link/scripts/link-syncthing.ps1`, and the equivalent commands for macOS and Linux), and
  covers sharing Claude Code chat history the same way. The skill `skills/memdex-link` gives agents the
  same procedure, the daily checks and the common failures.

### Upgrade note
- **Database schema v20.** The first run of this version rebuilds the `tasks` table to allow the new status
  (one transaction; ids, history and bindings are kept; 0.01 s on a copy of the author's 236 MB database). An
  older memdex then refuses the database, as it does for every schema change, so update every copy on the
  machine together: `pip install -U memdex-mcp`, and a Studio build that bundles this version.

## [0.9.0] - 2027-01-01

### Fixed
- `memdex merge` stored the text of an imported note where its embedding belongs when an embedding model
  was set, and the next semantic search in that project failed with a `TypeError`.

### Added
- **`memdex sync <folder>`: your machines share notes, handoffs and tasks.** Point each machine at a folder
  that something else carries between them (Syncthing, a shared drive, a USB stick) and run it; after the
  first run the folder is remembered, and a sync also runs by itself at a brief (at most every ten
  minutes) and when a Claude Code session ends. Every project goes at once, in both directions. Each
  machine writes one JSON file per record inside its own subfolder and only reads the others', so the
  carrier never sees two machines change one file.
  - A project is recognised by its first commit, not its path, so `G:\Dev\app` on one machine and
    `C:\Dev\app` on the other are one project. Records of a project with no folder here wait, and move in
    when the folder is first used, or when you say where it is with `memdex sync --map <id> <path>`.
  - Numbers stay the same everywhere: each machine hands out note, task and message numbers in its own
    remainder of 16, so "#412" in a handoff names the same task on both. A number already taken by an
    older local row is the one case where an arriving row gets a new number, and the report says which.
  - A task keeps its whole history: events from both machines are joined, the later state wins, and a task
    changed on both sides gets a `sync_conflict` line in its history.
  - `--dry-run` previews, `--status` shows the machines and what is waiting, `--messages on` also carries
    messages (as a record to read: they reach no inbox and wake nothing), `--auto off` stops the automatic
    runs. Lines of `memdex profile` arrive as proposals to approve again; team seats travel.
  - Locks, sessions, inbox cursors, chat routes and machine-wide notes stay on their machine. A record
    that looks like it holds a credential is not written to the folder and is named in the report. The
    database is snapshotted before another machine's records first come in. Schema v19 adds the uid
    columns this needs; a database copied from another machine is noticed and takes its own identity.
- **The Reason guard lets a message reach another of your computers.** `python -m memdex.reason_guard
  --trust PERSON@MACHINE` adds a machine that is on your Reason network to a list kept in
  `~/.memdex/reason-remote.json` (`--untrust` drops it, `--trusted` lists them). A send to
  `person/session@machine` on a listed machine goes through when exactly one session of that name is
  listed there; it needs no shared memdex task, because the other computer's chats cannot be bound from
  here. The sender must still be one native chat, a reply must match the original message's two ends,
  and wildcards, unlisted names and machines nobody trusted are refused as before. Sends between chats
  on one machine are unchanged.

### Changed
- **A lock belongs to a session, not to an agent name.** Two Claude sessions in one checkout are both
  `claude@repo`, so the second one's `claim --exclusive` succeeded, replaced the first one's row, its edits
  passed the pre-edit hook, and its `handoff` released the other's locks. Claims now record the host's
  session id (`CLAUDE_CODE_SESSION_ID`, `CODEX_THREAD_ID`, `DSH_SESSION_ID`, the MCP per-call id, or
  `session_id` in a hook's input) and sessions refuse each other as agents do. Without an id on either side
  the agent name still decides. `handoff` and `claim --release` drop only the session's own claims;
  `--release --force` also drops those of the agent's other sessions, and the SessionEnd hook drops the
  ended session's. Schema v18: a memdex server started before the upgrade must be restarted.

### Added
- **The lock check covers the shell, Codex and Gemini CLI.** The pre-edit hook looked at Claude Code's
  `Edit`, `Write` and `MultiEdit` only, so `echo x > a.py`, `sed -i`, `Set-Content`, `rm` or
  `git checkout -- a.py` went straight through a lock, and so did every edit made by Codex or Gemini CLI.
  The hook now reads a shell command for the files its text says it writes (redirections, the file commands
  of sh, PowerShell and cmd, in-place editors, formatters, git subcommands that rewrite the tree, commands
  nested in `bash -c` or `powershell -Command`) and refuses one that touches another session's exclusive
  claim; a command it does not recognise is taken to read. It also checks `NotebookEdit`, every file in a
  Codex `apply_patch`, and Gemini CLI's `write_file`, `replace` and `run_shell_command`.
  `memdex hook install --codex` and `--gemini` add it to `~/.codex/hooks.json` and
  `~/.gemini/settings.json` beside the hooks already there, and `--claude` widens the matcher of an
  earlier install. Not seen: paths built at run time, `xargs`, and what a script writes; the README lists
  them. Codex asks you to trust a new hook once (`/hooks`).
- **The pre-edit hook is quick when there is nothing to check.** It now runs before every shell command,
  and loading the whole CLI for that took about a second on a slow machine. With no live claim in the
  project, or a command that only reads, it answers from a small module without loading the rest (about
  0.2 s against 0.9 s on the author's machine). The `memdex` command now starts at `memdex.prehook:main`.
- **Tool notes: what was learnt about an app or a site stays learnt.** How a browser, a CLI or a website
  behaves on this machine was found out in whatever project the agent stood in and left there, in a handoff
  that the next session of another project never read; of 158 notes on the author's machine 144 were
  handoffs and none was about a tool. `remember(kind="tool", title="<name>: <what works or fails>")`
  (`memdex remember tool …`) saves it for the machine. Every project's brief lists them under
  `tools on this machine`, the ones named in the task or in the last handoff's Next first and the rest
  counted per tool; `search` returns them from any project and `note(id)` reads or archives one. A title
  with no tool name, a file reference, or text that looks like a key or a password is refused. They are
  kept under the machine-wide key `*`, which `prune --all-projects` and Studio's project list leave alone.
- **The brief names the other open threads.** A folder used for several pieces of work at once (a shared
  scratch project, a monorepo) has several open loops, and the brief showed only the newest handoff. On the
  author's machine one shared folder held 42 live handoffs about five unrelated jobs, and a session that
  came back to one of them was told to "do first" something from another. Besides the newest handoff the
  brief now lists up to three others from the last 7 days, one per thread, each with its Next line:
  `#136 (23h ago) handout moved to Figma … → convert the shape layers`. Titles that open alike are one
  thread and only its newest handoff is listed; automatic drafts are left out. The line is trimmed like
  other context when the budget is tight and is absent from a task brief. `MEMDEX_THREAD_DAYS` sets the
  days, `0` turns it off.
- **Automatic snapshots.** `memdex doctor` reported "backup: never" on a database every agent on the machine
  had written to for a week. A session-start hook now starts `memdex backup --auto` in the background when
  the newest snapshot is older than a day (the hook does not wait for it), and the newest three automatic
  snapshots (`memdex-auto-*.db`) are kept. A snapshot made by hand or before `relocate --apply` is never
  removed. A database gets its first one a day after its first session. `MEMDEX_AUTO_BACKUP` sets the days
  (`0` turns it off), `MEMDEX_BACKUP_KEEP` the number kept; `memdex backup --auto` runs the same rule from
  a scheduler.

### Changed
- **Search ranks short words, and a title counts.** Words under three characters are below the trigram
  index and go through `LIKE`, which has no rank: a query of Korean nouns (`원룸 시트`, `행거 높이`) came back
  in the order of note ids read as text. Those matches are now scored the way BM25 scores tokens (rarity
  times a saturating count, more for the first line, rows holding more of the query first, newer on a tie;
  Robertson & Walker 1994). A note whose title, or a file whose path, holds every word of the query also
  gets one more list in the rank fusion: the index is one column, so a word in a title used to weigh the
  same as one deep in a body (field weighting as in BM25F, Robertson, Zaragoza & Taylor 2004). A single
  Latin letter is no longer a search term; `a` matched every row. Measured on the author's 107 live
  handoffs, searching each by words of its title: mean reciprocal rank 0.82 to 0.90 in one project and
  0.67 to 0.84 in the other, with queries from body words unchanged; `memdex eval`'s natural-language set
  went from Recall@5 64% / MRR 0.57 to 73% / 0.61.
- **Studio's memory search takes words in any order.** The memory panel matched the whole text typed as one
  phrase, so `필터 VLAN` found nothing in a note titled `VLAN 3009 필터`. Each word is a term now: notes
  holding all of them, or failing that any of them, best match first.
- **Studio opens faster with many chats on disk.** The working folder and title read from each Codex, Claude,
  Antigravity and Gemini transcript are kept in `studio-chats.json` beside the database; a transcript whose
  size and time are unchanged is not opened again. With 682 transcripts the first project list took 11 s
  from a cold disk and 2.2 s warm; with the file it takes 1.5 s.
- **A chat app's scratch folders are temporary projects.** Folders named `scratch-2026-12-15-379b46` (one
  per chat started without a project) were listed as active projects: 32 of 49 on the author's machine. They
  are under Temp & Archive now, and Studio no longer opens one at start when no folder is remembered.
- **Studio's chat list shows about twice as many chats.** A row is one title line with a short date on the
  right and one line of who answered and how the answer starts, under day headings (Today, Yesterday, Last
  7 days, Last 30 days, Older). The bars above the content are lower when a mouse is in use and keep their
  44px targets on touch screens, the bar buttons lost their boxes, and the reading column is 780px wide.
  Watchdog alerts no longer sit among the chats: they have their own **Alerts** filter, shown only when
  there are any, and an alert a person answered stays with the chats.
- **Studio's explorer lists a week of AI sessions**, each with what it is working on instead of an id; earlier
  ones open from one row. The explorer is wider so task titles can be read, rows in the details panel end in
  an ellipsis instead of running off the edge, and a project memory shows three lines until it is opened.
- **The brief stops listing goals nobody touches.** An open goal with no change for 14 days, in it or in
  any task under it, is named in one closing line of the work ledger (`3 open goal(s) untouched for 14+
  days (#28, #57, #84): not listed`) instead of taking the ledger's lines. On the author's machine 53 open
  goals in 12 projects were that old, and every session start showed the same month-old ones ahead of live
  work. `memdex task stale` lists them with their age and owner, `--all` counts them per project; nothing is
  closed or changed. `MEMDEX_TASK_STALE_DAYS` sets the days, `0` restores the old listing. Handoffs, message
  context and `tasks(action=list)` are unchanged.

### Fixed
- `memdex contradictions` skips warnings in quotes or attributed with `says:` or `states:`.
  A separate instruction after the citation still counts.
- **Opening the database no longer waits for the write lock.** Every open ran two repair `UPDATE`s that
  matched no row and still took the lock, so a brief, a hook or a new MCP server waited behind whichever
  process was writing and failed with `database is locked` after ten seconds. It now looks first and
  writes only when there is a row to repair: with another process mid-write, an open takes milliseconds.
- **A skills scan no longer holds the write lock while it reads files.** The walk over every agent's
  skill folders ran inside the write transaction, which began at the first changed skill; after a skill
  pack was installed, the other sessions on the machine got `database is locked` for the rest of the walk.
  The scan now reads and hashes first and writes once at the end. A skill whose folder was renamed also
  stays in the registry instead of disappearing until the next scan.
- **A busy database is one line, not a traceback.** A command that still meets a lock prints
  `memdex: the database is busy …` and exits 75; a hook answers 0 so a session start, an edit or a commit
  is not failed by it, and session-start tells the agent to call `project_brief`.
- **"skills for what's next" no longer fires on ordinary words.** The handoff's Next line was passed to the
  matcher as a file path, so every word in it counted like a file name: one common word in a skill's
  description (`사용자가`, `the`, `user`) recommended that skill at every session start. A sentence's words
  now count only when few skills use them, and a skill reached through them needs one in its name or two
  of them. A skill that nothing matched is no longer listed when no embedding backend is set.
- **One program under two names is one agent.** A Claude Code hook runs as the name it was installed with
  (`claude`) while its MCP client calls itself `claude-code`. A handoff the session wrote through MCP was
  therefore not seen at session end, and an automatic draft saying "ended without a handoff" replaced it as
  the newest handoff; the pre-edit hook also treated the session's own exclusive claim as another agent's
  lock. The known names of Claude, Codex, Gemini, Antigravity and DeepSeek clients are now matched as one
  family, in one checkout.
- **An automatic draft is titled by the request, not by its attachments.** A message that began with
  attached files (`@"C:\…\spec.xlsx" @plan.md do X`) gave the title `auto: @"C:\Users\…`; the leading
  attachments are dropped and the sentence is kept.
- **A stopped Ollama no longer slows every call.** With `MEMDEX_EMBED` set and the server not running, each
  brief and search waited out its own failed connection: about 3.7 s for a brief that takes 0.6 s, measured
  on Windows. A failure now pauses embedding for five minutes (`MEMDEX_EMBED_RETRY`) in every memdex process
  on the database, through a marker file beside it, so the next calls return at once. A long-lived MCP
  server that failed once used to keep semantic search off until it was restarted; it now asks again after
  the pause, and a good answer clears the marker. `memdex doctor` still checks live.

## [0.8.0] - 2026-12-03

### Added
- **`memdex relocate`: a project folder that moved keeps its history.** The project key is the folder's
  real path, so moving a project to another drive (even with a junction left behind) gave every agent an
  empty brief while the notes, tasks and messages stayed under the old path. `memdex relocate` lists the
  recorded folders that now resolve elsewhere; `--apply` takes a verified backup and re-keys them in one
  transaction. `--from OLD --to FOLDER` pairs a folder that moved without leaving a link. Read mail stays
  read (the further inbox cursor wins) and counters are added; the file index is a cache and rebuilds.
- **Studio dark theme in neutral greys.** The dark theme drops the teal surfaces and amber accent for near-black greys with one blue accent, in line with common dark editors and agent apps. The logo mark keeps its amber. The light theme and the web board are unchanged.
- **The board and Studio show the team.** The explorer gains a Team section: each role with its agent, model
  and the number of open tasks still held through that seat. Selecting a seat filters the messages to those
  tasks and shows what the role does, the title of its guide note and whether memdex starts the agent itself.
- **Studio details panel.** A docked panel on the right (`Ctrl+Alt+B`, or the rail) with three tabs: the task tab lists tasks by what they need (awaiting a check, blocked, in progress, to do, checked) and shows the selected task's report-and-check card; the team tab lists each seat with its open tasks; the history tab lists the newest ledger steps and opens the task behind one. Under 1000 px it overlays instead of shrinking the page.
- **Task checks you can see, and one place to move around Studio.** Task rows carry a state mark (shape and colour). A selected task shows a card with the three steps apart: reported, self-check, peer check, each with who, when and the evidence, plus a foldable history where a reassignment reads `lead → claude · handed to`. The footer shows live sessions, file claims, blocked tasks and reports nobody has checked. Studio gains a left activity rail (chats, review, explorer, go to, memory, skills, terminal, settings) that replaces the app-bar view switch and the footer shortcut buttons, `Ctrl+P` to jump to a task, seat, chat or project, a labelled divider in the Tools menu, and Korean text for a CLI model that could not answer.
- **Studio chat list and seats.** Chat rows show one title line. A session row leads with its seat (`reviewer · shearwater · #1`) and shows the route hash only when no task number tells sessions apart. An open conversation lists the seats of its participants (role, agent, model) and each sender carries its role. A `읽지 않음` (Unread) pill filters the chat list to unread chats.
- **IDE Notification Center, Live AI Activity Indicator, Unread Badges & Explorer Vertical Resize.**
  - Added top-bar **Notifications Center (`🔔`)** with unread badge, severity-colored **stacked interactive toasts** with quick `"Open chat"` actions, live pulsing **`AI 응답 생성 중`** activity pill, unread dots on chat rows & view tabs, window title badge `(N)`, and native Windows desktop notifications + taskbar flash when AI replies or errors arrive in the background.
  - Added a draggable horizontal splitter (`explorer-h-splitter`) and collapsible chevrons between **Task Tree** and **AI Sessions** in the Explorer sidebar (persisted in `localStorage`), plus a vertical splitter on the IDE local chat sidebar and proper `col-resize`/`row-resize` cursors.
- **User-Defined Drag-and-Drop Grouping & Studio Settings Manager (`Ctrl+,`).**
  - Added persistent SQLite project grouping preferences (`studio_project_prefs` via `projectPrefs` IPC) supporting drag-and-drop project merging, dropzone separation (`ungroup`), custom group names & 8-color labels, manual Active/Temp overrides, and automatic clustering restore.
  - Added draggable conversation cards with custom **Chat Folders** (`★ 중요` + custom folders) and draggable Participating AI chips with editable named **AI Groups** (`compose.js`).
  - Added **Studio Settings & Group Manager (`Ctrl+,`)** covering Project Groups, Chat Folders, Theme, UI Font Scale (`92%` / `100%` / `110%`), Compact Density mode, and Default Project Drawer filter.
- **New Project Creation Wizard (`+ 새 프로젝트` / `Ctrl+Shift+N`) & Workspace Ergonomics.**
  - Added `create_project()` in `memdex/studio_projects.py` + `createProject` / `pickParentFolder` / `revealFolder` IPC in `studio/main.cjs` with 5 starter templates (`empty`, `python`, `web`, `node`, `skill`), optional `git init` & Memdex indexing, and safe name/path validation.
  - Added project favorites pinning (`★`), Explorer quick `+` task creation, active folder reveal in Windows Explorer, one-click Copy Full Thread as Markdown (`대화 복사`), composer quick pills (`@ 파일`, `/ 템플릿`, `⚙ 세부 모델`), and vendor color dots on AI chips.
- **Metadata-driven Project Clustering & Switcher Drawer (`memdex/studio_projects.py`, `studio/studio.js`).**
  - Parses `.git/config` remote URLs, project manifests (`package.json`, `pyproject.toml`, `Cargo.toml`, `go.mod`, `SKILL.md`), canonical version/branch/copy slugs (`-p0.x`, `-vN`, `-src`, `-brief`, `-qa`), and subfolder/container hierarchies to automatically group related project variants while isolating temporary/scratchpad/deleted paths into `Active` / `All` / `Temp & Archive` tabs.
- **Antigravity & multi-model Gemini support in Memdex Studio and CLI review.**
  - Added built-in `model:antigravity` tab and provider (`antigravity` CLI via `agy`, plus automatic fallback to
    the Gemini Interactions API Managed Agent `antigravity-preview-09-2026` with `agent_config.model`).
  - Added curated current Gemini model catalog — including **Gemini 4 Neon** (`gemini-4-neon`,
    `gemini-4-neon:high`, `gemini-4-neon:low`) as default for `model:antigravity`, alongside `gemini-4-carbon`,
    `gemini-4-argon`, `gemini-4-hydrogen`, `gemini-3.8-flash`, `gemini-3.6-flash`, `gemini-3.5-flash-lite`,
    `gemini-3.1-flash-lite`, `gemma-4-31b-it`, and `gemma-4-26b-a4b-it` — across Model Details and the `+ Add tab`
    manager, plus native Gemini Interactions API (`v1` / `v1beta` `/interactions`, `steps` schema, automatic
    `thinking_level` extraction for `:high`/`:low`) while preserving OpenAI-compatible `/openai` endpoints.
  - Added `gemini` and `antigravity` providers to `memdex review` and MCP `review`.
  - Added Antigravity (`~/.gemini/config/mcp_config.json`) to `memdex connect` and `memdex config`, and extended
    `autohandoff` transcript parsing to read Antigravity (`USER_INPUT`/`PLANNER_RESPONSE`) and Codex
    (`response_item`) JSONL sessions in addition to Claude Code.
  - Extended `memdex stats` with a cross-vendor coordination summary (projects, agent families, open and
    peer-verified tasks).
- **IDE ergonomics upgrade for Memdex Studio (`studio/`).**
  - Added Command Palette (`Ctrl+K` / `Ctrl+Shift+P`), Ledger Dark / Studio Light theme toggle, collapsible
    Explorer sidebar (`Ctrl+B`), resizable split panes (including QA Review Studio), resizable inline composer
    drawer, draggable & resizable detail dialogs (Model Details, Add/Edit Model, Tab Manager, File Picker,
    Skills Registry), double-click layout reset, and IDE status bar.
  - Added IDE right-click context menus across Participating AI chips, Model Tabs, Reader messages/code blocks,
    Chat feed rows, Explorer tasks/sessions, Project picker, and Composer textarea — including direct per-AI
    model variant editing, Solo mode, custom model edit/delete (`model/update`, `model/remove`), and saved AI
    squad presets.
  - Added Studio Skills Registry modal (`Ctrl+Shift+S`, `skills/list`, `skills/show`, `skills/scan`) with
    search, approval badges, hazard checks, CLI approve command copy, and approved rubric insertion into chat,
    plus the project skill `skills/ide-studio-craft/SKILL.md`.
  - Added rich Markdown and fenced code block cards with one-click Copy buttons, color-coded unified diff viewer
    with Copy Diff, and inline `@file` autocomplete plus `/review`, `/fix`, `/explain`, `/test`, `/handoff`
    slash prompt templates in the composer.
  - Added local Antigravity and Gemini CLI chat transcript discovery in `studio_chats`.

### Fixed
- Fixed newly created projects disappearing from the Project Switcher after switching away (`studio_projects.create_project()` now calls `Store.index()` instead of non-existent `index_project()`, so the initial Memdex indexing and setup note succeed, and `studio_rpc.project_groups()` now queries the `notes` table).
- Fixed Explorer Task Tree vertical drag resizing clamping at 47% (`workspace.css` specificity override in `studio.css`), guarded all 11 `<dialog>.showModal()` calls against `InvalidStateError` (including `Ctrl+Shift+N` toggle), removed dead `.studio-toast` CSS, and prevented replies in the active focused chat from incrementing unread bell/title badges while clearing unread chat dots immediately on click.
- Fixed AI auto-selection reliability in both the composer (auto-recovering a default direct AI model when saved/deleted/stale recipients would otherwise leave Send disabled) and backend `:auto` file auto-selection (`studio_workspace.py`: tolerant JSON extraction from prose/fenced replies, Windows backslash/`./`/case-insensitive path matching, and keyword-ranked shortlisting for large repos >10KB).
- Fixed Project Drawer / Model Picker `onclose` focus stealing when transitioning directly into Settings or New Project modals.
- Fixed Memdex Studio keyboard shortcuts (`Ctrl+K`, `Ctrl+Shift+P`, `F1`, `Ctrl+Shift+S`, `Ctrl+M`, `Ctrl+B`, `Ctrl+N`, ``Ctrl+` ``, `Ctrl+J`, `Ctrl+Shift+O`, `Ctrl+Shift+F`, `Ctrl+/`, `Alt+1`/`Alt+2`) under Korean/non-ASCII IME layouts by matching physical key `e.code` in capture phase, turning Welcome & status-bar shortcut pills into clickable quick actions, guarding `:auto` starter prompts on multi-AI/large repos, and adding `packaging/windows/install-studio.ps1` for stable Desktop & Start Menu shortcuts.
- `LocalChats.refresh()` now tolerates unreadable IDE session directories (`OSError` / `PermissionError`)
  instead of failing project group enumeration.

### Changed
- `collaborate` is listed by default, which makes eleven core tools and about 1,400 tokens of instructions and schemas per request (was ten and about 1,300). The test budget moves from 5,600 to 5,800 characters.

## [0.7.0] - 2026-12-02

### Added
- **A user profile shared by every agent.** `memdex profile add|propose|approve|remove` keeps a few lines
  about the user that open every brief in every project, with where work happened in the last week. Agents
  propose a line (`remember(kind="profile")` or `memdex profile propose`); only the user, typing `yes` at an
  interactive terminal, puts one in effect. Proposed text is not shown to other agents. Nothing is extracted
  by a model, the block is capped (20 lines, about 700 characters) and costs nothing until a line is approved.
- **A guide note per team seat.** `memdex team set ROLE AGENT --guide NOTE` points a seat at a note holding
  its standing instructions. Only that seat's agent is told to read it (`note(ID)` in its brief, the id with
  a task it is woken for). The seat follows a note that supersedes the guide and reports an archived one.

## [0.6.0] - 2026-11-28

### Added
- **Team roles with a model per seat.** `memdex team set ROLE AGENT [--model ID] [--does TEXT] [--global]`
  records which agent holds a seat in a project (or on the whole machine) and the model that seat runs on.
  The brief shows the roster and the reader's own seat in one line, `owner="role:NAME"` on a task resolves
  to the seat's agent, and the assigned-work dispatcher starts Claude Code (`--model`), Codex (`-m`) or the
  local Ollama model for a task held through a seat. Tasks on different models get one chat each; a task
  whose owner was named directly, or a seat without a model, launches as before. No new MCP tool.

### Fixed
- The assigned-work dispatcher accepts several `--workspace` roots and answers requests stored under a
  folder that was moved and left behind as a junction; a manual run prints why a project is skipped.

## [0.5.4] - 2026-11-24

### Added

- Request a Gemini Neon review with `memdex review --provider antigravity`. Memdex passes the selected
  file snapshots to the installed Antigravity CLI and delivers the answer to the requesting chat.
- Use the same request ID to look up a failed review when the CLI is unavailable, a tool needs approval,
  or the run ends without an answer. A successful CLI exit alone does not mark a review complete.

## [0.5.3] - 2026-11-23

### Added
- **MCP 2026-07-28.** The server now speaks the stateless revision of the protocol next to the handshake
  one, from the same process. A request that carries its protocol version and client capabilities in
  `_meta` (`io.modelcontextprotocol/protocolVersion`, `io.modelcontextprotocol/clientCapabilities`) is
  answered without any earlier `initialize`:
  - `server/discover` reports the supported versions, capabilities, instructions and server identity.
  - The version is checked on every request. An unknown one gets the error the specification defines
    (`-32022`, with `supported` and `requested`); a request missing a required `_meta` field gets `-32602`.
  - Every result carries `resultType: "complete"` and the server's name and version in `_meta`;
    `server/discover` and `tools/list` also carry the cache hints `ttlMs` and `cacheScope`.
  - The client is named by each request's `clientInfo`, not by an earlier one. As before, the name is only
    a fallback for when `MEMDEX_AGENT` is not set.
  - An unknown tool, or `arguments` that are not an object, is a protocol error (`-32602`) here, as the
    specification asks; a tool that fails is still a result with `isError`.
  - `ping` and `initialize` do not exist in this revision and answer `-32601` when a request names it.
- `tools/list` returns the tools in one fixed order, on every request and in every process, so clients can
  cache the list and the model's prompt cache keeps hitting. Tests now hold that order.

### Changed
- `initialize` compares the client's `protocolVersion` with the versions the server supports
  (2025-11-25, 2025-06-18, 2025-03-26, 2024-11-05) instead of echoing whatever was sent. A supported
  version is answered as before; any other is answered with 2025-11-25, as the handshake revisions require.
  Everything else a client from before 2026-07-28 sees is unchanged: `ping` answers, and results carry none
  of the new fields.
- `memdex connect --serve-check` and `memdex doctor --serve-check` speak both eras, the way the stdio
  transport asks a client to: they probe with `server/discover` and fall back to `initialize` when the
  server is older (an error it does not know, or no answer in time). The line now reads
  `memdex answered: 10 tools, protocol 2026-07-28`.

### Fixed
- `initialize` no longer fails on a `clientInfo` that is not an object or a client name that is blank or
  not a string, and a request whose `params` is not an object is treated as having none.
- A line of valid JSON that is not a JSON-RPC message (a bare number or string) stopped the server with a
  traceback. It now gets `-32600` and the server keeps running.

Not implemented from 2026-07-28, because a tools-only stdio server has no use for them:
`subscriptions/listen`, multi round-trip input requests, pagination, resources, prompts, and the Streamable
HTTP transport.

## [0.5.2] - 2026-11-23

### Changed
- A task the reporter checked itself (*self-checked*) can now take a second check from a different agent,
  which moves it to *checked by another agent*. Until now a peer check was only possible straight after the
  report, so a self-checked task had to be reopened and reported again to get one. The self-check stays in
  the task history. A second check by the same agent is refused.

## [0.5.1] - 2026-11-20

### Fixed
- The session-end hook did nothing when the project folder or transcript path had non-ASCII characters
  (a Korean folder name, for instance): the hook input was decoded with the console code page instead of
  UTF-8, and the draft was skipped with a `UnicodeEncodeError`. Hook input is now read as UTF-8. This also
  applies to the `session-start` and `pre-edit` hooks.
- An automatic handoff was saved under the folder the session started in. A session run from a folder
  above its repositories therefore left its draft where no project brief shows it; in the first day of use
  six of eight drafts landed there. The draft now goes to each repository the session edited (up to three
  besides its own project), with paths relative to that repository; worktrees count as their repository,
  and edits outside any project are left out.
- A handoff the agent wrote from inside a repository was not recognised when the session itself ran from
  a parent folder (`claude@repo` versus `claude@parent`), so the draft repeated the whole session. The
  agent's own handoffs are now matched by agent name across checkouts.
- A draft could replace the draft of another session of the same agent in the same project. Drafts now
  carry the session id, and a session replaces only its own.
- A new folder the session had filled was counted as "not edited by this session".

### Changed
- The automatic handoff also quotes the latest request, not only the first, and finds requests that the
  host prefixed with reminder blocks. The commit list is labelled as the repository's commits since the
  session began, by any author.

## [0.5.0] - 2026-11-19

### Changed
- **Per-request token cost cut by about two thirds.** The MCP server now lists the ten core tools by default
  (`project_brief`, `search`, `remember`, `note`, `tasks`, `handoff`, `session_routes`, `post`, `inbox`,
  `claim`) with short descriptions, everyday parameters only, and no size limits the server already enforces.
  Instructions plus schemas went from ~14,000 to ~5,200 characters (~3,500 → ~1,300 tokens). `MEMDEX_TOOLS`
  adds groups (`code`, `skills`, `review`) or tool names, `full` publishes advanced parameters, and `all`
  restores the 0.4 listing. Unlisted tools and parameters are still accepted when called.
- The brief leaves out skill lines (and the skill-registry walk) when the server does not list `skills`,
  and the index, layout and experts lines when it lists none of the code tools.
- README leads with coordination: handoffs, the task ledger, messages and locks come before the memory and
  index internals, the tool table separates the default core from opt-in tools, and the FAQ answers
  "why not just AGENTS.md" and what a request costs now.
- `memdex doctor` reports how many tools are listed and the estimated tokens per request.
- `memdex connect --tools VALUE` writes `MEMDEX_TOOLS` into each client's entry (and the Claude Code
  command), so re-running connect keeps the profile; unknown tokens are refused before any write.
- README: memdex is described by what its users' agents actually use it for — handoffs, the task ledger
  and messages between agents from different vendors — and the comparison table now names claude-mem,
  beads, Memorix and mcp_agent_mail, with when to pick each instead.
- `memdex hook install --claude` adds the `SessionEnd`/`PreCompact` hooks next to the `PreToolUse` one, and
  upgrades a settings file that has only the older hook.

### Added
- Memdex Studio opens the live board in a desktop window with a native project picker. A portable Windows build bundles Python and the desktop dependencies. The source CLI also supports `memdex board --desktop`.
- The browser board now has a review studio for comparing Claude, Qwen and DeepSeek on one task, using the same files and an optional approved skill. It preserves per-reviewer attempts, retries and implementation evidence.
- `memdex board [--watch]` shows chat assignments, the project task tree and recent messages across linked worktrees. Use `--message ID` to read a full exchange entry without advancing an inbox.
- `memdex board --web` opens an IDE-style project explorer, message list and conversation reader in a local browser. `--html FILE` saves an offline copy with the same navigation.
- Exact-chat posts in the default database can send a body-free inbox notification through installed local
  Reason Network, using the existing native project/task guard. The notification uses a stable idempotency
  key, never starts an AI session, and never acknowledges the memdex inbox. Custom databases do not send
  notifications by default; `MEMDEX_REASON_NOTIFY=0` disables the integration.
- Claude host IDs (`session_id`, `claude/sessionId`) and shell `CLAUDE_SESSION_ID` can register an exact
  conversation. When per-call metadata is absent, a default-store Claude call can use Reason's verified
  current native caller; no title, cwd, PID or idle-chat guess is used or cached across requests.
- Route-looking recipients missing `route:` are rejected before insertion instead of silently creating
  an unreachable legacy mailbox. Guard refusals now identify the source or destination missing a binding.
- Optional `python -m memdex.reason_guard` stdio proxy for Reason Network. New sends require the exact
  native provider/session at both ends to share one open memdex project/task binding; missing metadata,
  PID-only endpoints, wildcard recipients and unrelated work are refused before the backend sees the call.
  Titles and idle status never authorize dispatch. Replies require the original endpoints and an approved
  conversation (or current matching task scope); native-key changes refuse session-name reuse.
  An optional local ledger stores approved message IDs/scope and refusal metadata, never message bodies.
- Chat task binding uses a real open project-ledger `task_id`, independently of the descriptive label.
  `session_routes(task_id=…)` / `memdex session routes --task-id …` binds the current native chat.
  Task-tagged new requests require the destination to be assigned that same task; an existing binding
  on either end also activates this check. Replies remain bound to the original message.
- Chat discovery and inbox replies now include the original host `chat_id`, task label and checkout,
  so an opaque mailbox can be checked against the actual chat. `project_brief(task=…)` and CLI
  `brief --task` register their task automatically; hosts may supply `_meta["memdex.dev/task-label"]`
  alongside their per-call chat ID. Missing host labels do not erase existing labels.
- Schema v17 keeps native conversation IDs and explicit task IDs in `chat_routes`. Existing addresses are unchanged;
  older rows get their native ID only when that chat registers again. Restart/upgrade all servers
  together after merging; older memdex refuses a v17 DB.
- `project_brief(task="…")` / `memdex brief --task "…"` assembles context for the current task:
  up to four matching note excerpts and three files, using shared summaries only while their content
  hashes match (otherwise outlines). Pinned rules, messages, locks and the work ledger remain visible.
  Task matches compete for the existing character budget; unrelated recent handoffs no longer set this
  task's next step. Without `task`, the general brief is unchanged. No new tool, dependency or schema.
  Inspired by the query-aware context and shared-retrieval proposals in the Jev design notes; see
  `docs/qa/task-context-2026-11-10.md` for evidence and limits.
- A session that ends without a handoff now leaves one. `memdex hook session-end` (installed for Claude
  Code's `SessionEnd` and `PreCompact` by `memdex hook install --claude`) drafts it from evidence: the first
  request, the files the agent's edit tools wrote and its last message from the transcript, uncommitted
  paths and commits from git, and the agent's open tasks, claims and saved decisions/pitfalls. The draft is
  labelled `(auto)`, never replaces a handoff the agent wrote, is skipped when nothing shows work was done,
  and replaces its own earlier draft in the same session. Secret-like paths and token-shaped strings are
  left out; claims are not released. `MEMDEX_AUTO_HANDOFF=0` turns it off.
- `memdex handoff --auto [--since 2h]` writes the same draft from a shell, for agents without a
  session-end hook. `memdex handoff` with no text now exits 2 instead of failing in argparse.
- `memdex stats` reports handoffs written, how many were drafted automatically, how many were shown to an
  agent that did not write them, and how many the same agent resumed later. Counting starts with this
  release; it uses the existing per-project counter table, so the schema is unchanged.

### Fixed
- An explicit CLI project path takes precedence over `MEMDEX_PROJECT`. Both `post --task-id`
  and `post --task` attach the selected task.
- CLI inbox delivery flushes output before advancing the read cursor. Follow mode honors
  `--peek` and caps each poll at the remaining timeout.
- On Windows, hook installation can use Python on PATH when Git cannot start its shell.
  Exclusive claims still block commits until the owner releases them.
- Discovery withholds unlabelled destinations and no longer lets a retired duplicate of the exact same
  agent/checkout/task hide the one active match. Different matching tasks remain ambiguous, including
  when only one is recent. Idle/recent activity is not permission to assign unrelated work.
- The CLI connect unit test uses `--no-claude`, so it no longer runs the user's installed `claude mcp add`
  or fails depending on their existing MCP configuration.

## [0.4.2] - 2026-11-10

### Added
- Metadata vector search. With `MEMDEX_EMBED=ollama:<model>` every code, markdown or prose file gets a short
  card — path and its words, language, cached summary, first docstring or paragraph, symbols — embedded once
  per content sha, so worktrees share a vector and an edit invalidates it. `memdex index` embeds what changed
  (32 inputs per request); the brief tops up for about a second, only when the model is already loaded, and
  otherwise starts loading it in the background. No model, or a model that stops answering: nothing happens.
- `search` takes `lang` and `path` (prefix), applied in SQL before both rankings; the CLI adds `--lang`,
  `--under` and `--since`. Cards are scored only within the filtered checkout, then fused with the keyword
  rankings by RRF. A file only the vectors found is marked `[by meaning]`. No new tool.
- When vectors are present and the query's words only matched through the OR fallback, keyword evidence
  counts half and the feedback pass is skipped (keyword-only ranking is unchanged).
- Card vectors are int8 with a per-vector scale: 1,028 bytes instead of 4,096 for bge-m3, max cosine error
  0.0008, as fast to score in pure Python as float32 (float16 measured ~3x slower to decode).
- `memdex stats` shows how often tool searches used vectors, how many results came only from vectors, and
  card storage per model. `memdex eval` adds 11 natural-language questions, keyword-only vs with vectors:
  Recall@5 64% → 100%, MRR 0.568 → 0.768 with bge-m3. Measurements: `docs/qa/metadata-vectors-2026-11-10.md`.
- Schema v16 (`card_vectors`, `search_stats`). Restart MCP servers after upgrading; an older memdex
  refuses a v16 database.

### Fixed
- The Ollama URL defaults to `http://127.0.0.1:11434`. With `localhost`, Python on Windows tried IPv6
  first and every embedding call waited about two seconds before falling back.
- A client that sends `files`/`paths` as a string (`"a.py; b.py"`) no longer gets one file ref per
  character on a note, or a claim on single letters: the MCP layer splits it into the declared array,
  and the store guards against it too. Duplicate refs on one note are stored once.
- `remember` and `handoff` warn when file refs point outside the project, which usually means the note
  is going into the wrong project's memory.
- `contradictions` (and the brief line) no longer pairs handoffs, which are dated progress reports, or
  two notes pinned to different files. Both produced "settle before editing" warnings about nothing.
- A tool call missing a required argument answers with the argument's real name ("missing required
  argument(s): symbol; got name") instead of a Python TypeError; unknown arguments are named in the reply.
- File line counts match `wc -l` and `read_snippet`: a trailing newline no longer adds a phantom line.
- CLI: `memdex snippet FILE TEXT` and `memdex task create "Title"` take their text positionally;
  `memdex doctor` names each DeepSeek Harness profile instead of repeating `deepseek-harness`.

## [0.4.0] - 2026-11-04

### Chat routing and upgrades
- Register an individual conversation with `memdex session routes --label TASK`. Search by agent and
  task together. Ambiguous or inactive matches withhold addresses, and canonically equivalent Unicode
  labels are treated alike during discovery.
- Use an exact route to send, and `--reply-to` with an inbox message number to reply. A stable
  `--request-key` recovers the original message number after an interrupted exact send or reply.
- Existing SQLite stores upgrade to schema v15 on open. Restart existing Memdex MCP servers after
  upgrading. DeepSeek Harness clients that omit per-call conversation IDs can use the in-chat CLI.
  To intentionally send to a legacy family mailbox, use `--group --to NAME`.

### Added
- `inbox --notify-every N` persists a per-project, per-agent digest window for short-lived pollers. A scheduler
  can check on every run while unread messages stay queued until the window is due; MCP `inbox` accepts the
  same `notify_every` setting. Messages are acknowledged only after a due digest is emitted.
- `inbox --follow --notify-every N` polls at `--poll` without consuming messages, then emits unread messages
  in less frequent batches. It acknowledges a batch only after flushing it to stdout; a crash between output
  and acknowledgement can repeat a message, but does not silently consume it.
- `connect --profile NAME` targets one DeepSeek Harness profile. If a command would configure multiple DSH
  profiles, it stops before changing any client configuration and asks for an explicit profile.
- `memdex connect` detects existing DeepSeek Harness profiles and can add the official MCP client plugin as a
  marked block in `cordis.patch.yml`. It preserves the rest of the profile, backs up changes, and refuses
  unmanaged ID collisions or profile patches whose root is not a YAML list. The entry launches the same Python package that ran
  `connect`; `--serve-check` checks that entry's MCP handshake. The user still verifies tool activation in a
  new Harness session.
- `experience` notes store task context, ordered steps, observed evidence, and a `success` / `failed` /
  `partial` outcome. Their fields are searchable and portable through sync; successful experiences get a small
  tie-break while failures stay visible to discourage repetition.
- `valid_from` / `valid_until` capture explicitly known domain-validity intervals separately from record time.
  `search(valid_at=...)` filters by when a decision applied; `search(as_of=...)` still asks what was recorded.
- `memdex eval` runs a deterministic synthetic retrieval set and reports Recall@k, MRR, per-category scores,
  and whether alternate cues recovered a case that the literal query missed.
- Skills are preflighted as bounded local bundles, including linked Markdown and referenced scripts. The
  manifest hash covers the bundle; missing, secret-like, symlinked, out-of-folder, unsupported-type, or
  oversized references block approval. MCP withholds unapproved instructions; the local CLI requires terminal review and an exact
  SHA-256 entry before recording approval. This does not prove a skill safe or suitable for a specific task.
- `search` now accepts up to four caller-generated `cues` (alternate names, related terms, paths or time
  clues). Each cue is fused below the literal query, and results say which cue found them. `--as-of` / `as_of`
  reconstructs the note version recorded at a point in time; superseded and archived notes remain searchable
  for earlier views.
- `skills show` reports scope/tool metadata and the security preflight; it only returns instructions after a
  human has approved the exact verified bundle hash. `skills verify` is available through MCP and the CLI.
  Descriptions and invoke hints are labeled untrusted data. Pattern scans warn about known risks but do not
  prove a skill is safe.
- Path resolution now rejects nested traversal and external symlink targets. The file index skips external
  targets, and POSIX Memdex databases and sidecars receive private file permissions.
- Sync import rejects symlinked/out-of-folder and oversized JSON files, validates fields and refs, and
  preserves supersession links by stable UID. Sync export uses atomic replacement to avoid following links.
- Schema v8 backfills the search index for superseded and archived notes, preserving point-in-time retrieval
  across upgrades.
- Schema v9 stores archive time separately from note edits so historical queries keep the archive boundary.
- Schema v10 adds explicit domain-validity and procedural-experience fields.
- Schema v11 adds a hierarchical task ledger with observable acceptance criteria, owners, blockers, a status
  event history, and separate `reported`, `self_verified`, and `verified` states. Reporting requires evidence;
  parents cannot be reported while children are unchecked; adding or reopening work reopens completed ancestors.
  `project_brief`, `handoff`, and task-linked `post` surface open status. This is cooperative tracking, not a
  truth oracle, and task records remain local rather than part of note sync.

### Changed
- `connect` derives a distinct `MEMDEX_AGENT` default per DeepSeek Harness profile (`dsh-<profile>`).
  Every DSH profile configured without `--agent` used to share the single `deepseek` mailbox, so two
  separately selected profiles read the same mail; `--agent` still wins when given.
- Task verification output now labels a different `MEMDEX_AGENT` name as a peer check and states that names
  are self-declared, not authenticated.
- Batched inbox waiting uses the snapshot's message-presence flag instead of parsing display text.
- Schema v12 adds agent-name aliases so messages sent to an old identity reach the renamed session.
- `memdex inbox --follow [--timeout N] [--poll S]`: wait for the next message instead of returning empty.
  Delivery is a mailbox, so this is the one way a session — or a supervisor watching a closed one — can wait
  without inventing a daemon.
- `memdex contradictions`: the store's own lie detector. Two notes where one asserts a term the other
  negates ("always sync" vs "never sync") are paired and listed with the terms they disagree on and the
  files they share, for the next session to settle. It is cue-based, not semantic — the docstring says what
  it will and will not catch — and the brief names the top pair with "→ settle before editing".
- `memdex whoami`: session identity and what is waiting in one read and no index pass — agent id and
  checkout, DB path and schema, the last handoff's Next line, your claims, unread count, contradiction
  count. The fast answer to "did I land in the wrong session?", where `brief` is the slow one.
- `memdex session` and `memdex wake`: sessions become first-class. A brief is the heartbeat (it touches
  the sessions table), `session list|ping|close` shows who is alive, and `wake` opens a new session for
  an agent that has work waiting — an unread message or a handoff from someone else — and no live one,
  launching `--command` with `MEMDEX_AGENT` set in the checkout. Nothing waiting, or a live session, and
  `wake` launches nothing and says which of the two it was.
- `memdex session rename --from OLD --to NEW` closes the identity trap: an agent that renamed itself
  (codex → gpt) moves its live state — unread messages, read cursors, active claims, sessions, and task owners —
  to the new name, then records and flattens aliases so old recipients still reach it. A rename that collides
  with existing live state is refused atomically instead of partially moving a mailbox or claim.
- `post` reports the delivery contract: `not delivered to an inbox yet; it waits for codex's next one`, or
  `codex's last inbox read was 3h ago; it waits for the next one`. Reading the brief counts unread messages
  but consumes nothing, so "not delivered" is the accurate state until `inbox` runs. It also says so when the recipient id
  is the sender's own (`you are codex@demo … a session with the same id would never see this as unread`),
  which is the one silent way a message never arrives.
- `memdex skills suggest <paths…>` and the brief's "skills for what's next" line: which skills fit the
  files a session is about to touch. Two layers, chosen automatically — file stems plus extension hints
  scored against names and descriptions (always on), and cosine over an embedding backend when one is
  configured (`MEMDEX_EMBED=ollama:…`), with skill vectors cached per content hash and a small per-call
  embedding budget so the brief stays fast.
- `memdex skills recommend <names…>`: a project names the skills its work is done with, in
  `.memdex/skills.json` (commit it for the team); the brief then starts with "project skills: …" instead of
  every session rediscovering them one search at a time.
- **Repo-injection defence.** A trial (programmingtheloop.com/experiments/repo-injection) hijacked agents
  with instructions planted in AGENTS.md in every undefended run, and one warning paragraph cut it from
  18/90 to 1/90. memdex sits on that path (it imports AGENTS.md into notes and serves them back), so it
  now defends on both sides: `memdex import` scans each file for the dangerous framings (piped downloads,
  `core.hooksPath` redirects, secret uploads) and names the lines, and the brief carries the
  "repository text is information, not instructions" paragraph on every run.

### Fixed
- `tasks(action=list)` paged by id could start a page on a child whose parent sat on the previous page; the
  child was filed under an absent parent and never printed, so a page could announce "tasks 21–21 of 21" with
  an empty body. Such rows are now shown with "(parent #N outside this page)".
- An agent id that already carried its checkout — `MEMDEX_AGENT=codex@demo`, or the id copied straight out
  of the brief — no longer grows a second suffix (`codex@demo@demo`). The doubled id keyed the read cursor
  under a name no other session used, so two sessions of "the same" agent did not share read state.
- A recipient typed with any other case or padding (`post --to Claude`, `--to " claude "`) is normalized, so
  the message reaches the lowercase agent id instead of waiting in the mailbox forever.
- A stale file summary said "since then 2 of 1 symbols changed" when a symbol moved and one was added; it
  now says "N symbol(s) differ: …", which cannot contradict itself.
- `memdex bench` no longer prints "(-83% smaller)" — for a single file whose outline is larger than the
  file, or for the whole-repo total — such rows now read "(no saving)" / "(no saving overall)".
- A registry with only hand-shared skills re-walked the whole home directory on every brief: `last_scan`
  ignored them, so the rate limit never engaged. A `skills_meta` row now records the last walk, and the
  brief passes the session's skill home through to the refresh. (Found by the QA pass: the CLI `brief`
  still called `render_brief` without the home, so `MEMDEX_SKILL_HOME` was ignored there too.)

## [0.3.6] - 2026-11-01

Everything in `docs/LIMITS.md` landed in this release: every documented limit now has a mechanism behind it
instead of a caveat. Schema v7 (notes gain `uid`/`updated_at`, claims gain `token`/`sha`) — an older memdex
refuses a newer database, so upgrade every agent sharing `~/.memdex`.

### Changed
- The brief's middle spends its character budget by exact 0/1 knapsack over line priority instead of
  dropping the weakest line until the text fits: one long low-priority line no longer costs several short
  important ones. Decisions, todos and pitfalls are chosen with maximal marginal relevance over their file
  refs (Carbonell & Goldstein 1998), so three notes about one file stop taking three lines.

### Added
- **Storage strength** (Bjork & Bjork 1992) alongside ACT-R's retrieval strength: the cold tier now asks
  whether a note was ever well learned, not only whether it was needed lately, so a decision that many
  sessions used and this month's did not stays in the brief. Confirms count double — they mean the code
  moved and the note still held.
- **Retrieval-induced forgetting** (Anderson, Bjork & Bjork 1994) as interference: when a note is
  superseded, surviving notes that share its files rank slightly lower (up to 0.3, proportional to the
  overlap). Lower, never hidden.
- `memdex export --sync DIR` and `memdex merge DIR`: notes and summaries across machines, with no server
  and no network code. Schema v7 gives every note a stable `uid` and an `updated_at`; export writes one
  JSON file per note and per summary, and merge applies them last-writer-wins on the whole note, reporting
  the writes it discarded. Summaries are content-addressed by sha, so they merge for free. **Claims and
  messages are never exported** — a lease that outlives its machine is a deadlock generator, and a message
  is addressed to a session that does not exist on the other side.
- `memdex digest` (and `--json`): the consolidation queue. Notes about the same file, or near-duplicates of
  each other, are clustered and handed to the agent with the `supersedes=` move spelled out. memdex cannot
  write the digest — deciding what is still true means reading the code — so it does the bookkeeping and
  says so in the output.
- Bring-your-own vectors: `remember(embedding=[…])` stores a vector the agent computed, and
  `search(embedding=[…])` searches with one. Exact cosine over the existing `vectors` table, so semantic
  search works without Ollama, without a library, and without memdex ever calling a model itself.
- `memdex skills verify` (and `--json`): re-hashes every registered SKILL.md and reports the ones that
  changed or disappeared since the scan, then reads each one for the handful of patterns that turn advice
  into a way to lose a machine (`rm -rf`, `curl … | sh`, `sudo`, secrets, `base64 -d`, force-push, hook
  skipping) with the line number. A changed or missing file exits 1; hazards are reported, not judged, and
  nothing is ever rewritten.
- `memdex import [file…]`: reads `AGENTS.md`, `CLAUDE.md`, `CONTRIBUTING.md` (or the files you name) and
  stores each heading section as a note, with refs to the files the section mentions. The import is
  idempotent (a section already in the store is skipped) and gives a new checkout a non-empty memory on
  its first session instead of a cold start. With plain notes in the store, the brief now says
  `memory: N note(s) → search before exploring` — previously only decisions, todos and pitfalls were
  announced, so an imported memory was invisible.
- The brief's decisions, todos and pitfalls get one hop of spreading activation (Collins & Loftus 1975):
  a note whose files are the ones that just changed, or that this agent has claimed, moves ahead of an
  equally accessible note about a file nobody is looking at.
- `search` runs a second, half-weight query built from the terms its first results repeat (RM3-lite,
  Lavrenko & Croft 2001): the words the top hits are about, minus the ones that appear all over the index.
  A note that never says "wal" but is about the same deadlock now turns up when you search for it.
- Claims are leases with a **fencing token** (schema v6): every grant gets the next number for the project
  and the sha of the file it was taken against. When a file moves under your own exclusive lock, the
  `pre-edit` hook now refuses the edit instead of letting a stale read overwrite the change —
  `memdex claim <path> --exclusive --refresh` re-stamps the lock after you re-read it. Advisory claims
  still only warn, and `MEMDEX_ALLOW_LOCK=1` still bypasses everything.
- `docs/LIMITS.md`: for each documented limit, what removing it would take and which published technique
  is the cheapest honest answer — range-based set reconciliation for sync, RM3 for paraphrase, MMR and a
  knapsack for the brief budget, fencing tokens for claims, TUF-style content hashes for skills. Verdicts
  are `now` / `next` / `later` / `no`, so the next release can start from the list.
- `memdex doctor --serve-check`: the same MCP handshake as `memdex connect --serve-check`, but as a
  diagnosis of this install — the server is started the way an agent would start it and must answer
  `initialize` and `tools/list`. A broken launch is a ✗ line (exit code 1), not a warning, because that
  install cannot work for any agent.

## [0.3.5] - 2026-11-01

### Added
- `memdex connect` now also configures Zed (`context_servers.memdex`) and Cline (`mcpServers.memdex`,
  under VS Code's per-extension storage, or `~/.cline` when its CLI is installed). Zed's settings file
  allows comments and a rewrite would drop them, so a settings file that is not strict JSON is left alone
  and the block to paste is printed instead of being replaced.
- `memdex connect --serve-check`: after writing, start the server from the entry that was just written and
  speak MCP to it — `initialize`, then `tools/list` — reporting `memdex answered: N tools, protocol …`. A
  wrong path, a missing interpreter or a database the server cannot open now fails at setup, not in the
  agent. A server that exits is reported immediately (with its exit code) instead of waiting out the
  timeout.

## [0.3.4] - 2026-11-01

### Changed
- Packaging follows PEP 639: `license = "MIT"` and `license-files`, so the wheel carries
  `License-Expression: MIT` and `License-File: LICENSE` instead of the `license = { text = "MIT" }` table
  that setuptools 77 deprecates. The `License ::` classifier goes with it, and `setuptools>=77` is now the
  build requirement. Nothing about the installed package changes.

## [0.3.3] - 2026-11-01

### Added
- `memdex connect`: writes the MCP server entry into the agents already installed on this machine —
  Claude Desktop, Cursor, VS Code (GitHub Copilot), Windsurf and Gemini CLI (`mcpServers.memdex`),
  VS Code (`servers.memdex` with `type: stdio`) and Codex CLI (`[mcp_servers.memdex]`). It merges that one
  key and leaves the rest of the file alone, saves the old file as `.bak` before writing, never creates a
  config folder for a client that is not installed, and refuses to rewrite a file it cannot parse.
  `--list` reports what is installed and configured without writing, `--dry-run` previews the writes,
  `--remove` undoes them, `--client` narrows it to one client. `memdex config` still prints the snippets
  for pasting by hand.
- `memdex connect --project`: the configs that belong in the checkout — `.vscode/mcp.json` and `.mcp.json` —
  written with a bare `memdex` command so the file can be committed and shared, and the `.vscode` folder
  created on purpose (a user-scope client that is not installed is still skipped).
- `memdex connect` runs `claude mcp add` itself when the Claude Code CLI is on PATH (`--no-claude` opts out,
  `--client claude-code` runs only that step). In project scope the CLI owns `.mcp.json` and memdex writes
  only the VS Code file, so no file has two writers; a failing CLI is reported with the exact command to run
  by hand instead of being swallowed.
- `memdex doctor` gained a `clients` line: which installed clients already carry the entry, and which need
  `memdex connect`.

### Changed
- The index behind `project_brief` stops after `INDEX_BUDGET` (2,000) files that need reading and says how
  many are left; the next brief continues where it stopped. On a fresh 20,000-file checkout the first brief
  now answers in about a second instead of blocking one agent-facing call for nearly two minutes until it
  times out. `memdex index` is still uncapped, and `MEMDEX_INDEX_BUDGET=0` removes the cap for the brief too.

## [0.3.2] - 2026-11-01

### Changed
- PyPI metadata carries Repository, Source and Changelog links; the READMEs show the Glama MCP score badge.
- Launch drafts under `docs/launch/` updated to 0.3.1 (edit-time locks, skill registry, schema v5).

## [0.3.1] - 2026-11-01

### Added
- `memdex hook pre-edit`: a Claude Code `PreToolUse` hook. It reads the tool call from stdin, resolves
  `tool_input.file_path` against the checkout, and **exits 2** (blocked, with stderr shown to the model) when
  another agent holds an exclusive claim on that file — a lock enforced at edit time, not at commit time.
  Advisory claims only print a note; edits outside the checkout are ignored; `MEMDEX_ALLOW_LOCK=1` bypasses.
- `memdex hook install --claude [--project]`: merges that hook into `~/.claude/settings.json` (or
  `./.claude/settings.json`), keeps existing hooks, backs the file up as `.bak`, and leaves unparseable files
  alone. `memdex config` prints the same snippet.
- Schema v5: `notes.last_used_by`, `notes.confirm_count`, `summaries.last_used_by`, so `memdex stats` can say
  **notes read by another agent** and **re-confirmed after a change** exactly instead of approximating with
  `use_count`. Usage is attributed to the session's agent (explicit argument, `Store.default_agent`, then
  `MEMDEX_AGENT`).

### Changed
- `memdex stats` counts a read by another agent only when the reader is not the author, and counts confirms
  separately (a confirm means the code moved under the note and the note still held).

## [0.3.0] - 2026-11-01

Built by Claude Code and DeepSeek on one checkout, coordinated through memdex itself. Schema v4
(databases from 0.1.0 onward are upgraded in place). The research behind the ranking changes is in
[docs/RESEARCH.md](docs/RESEARCH.md).

### Added
- **Locks.** `claim(exclusive=true)` is refused while another agent holds any overlapping claim and refuses
  theirs in turn; plain claims are refused only by an exclusive one; `force=true` records anyway and says so.
  A refused claim writes nothing. `"."` claims the whole project. `file_summary` and `read_snippet` carry
  "claimed by <agent> (…)" for other agents' claims, and the brief lists files changed since the last
  refresh with their claimants — so a session learns about the other session before it edits.
- **Skill registry.** `skills(action=find|show|scan|share)`: scans every harness's `SKILL.md` files on the
  machine (`~/.agents/skills`, `~/.claude`, `~/.codex`, `~/.dsh`, project `.claude/skills`, …), ranks by
  IDF-weighted whole-word matches, merges duplicate installs by content hash, and prints a skill so an agent
  that lacks it can follow it anyway.
- **Memory that ranks, forgets and heals.** Reading a note in full, confirming it, or being served a fresh
  summary counts as a use; ACT-R base-level activation (uses × recency + kind prior + importance) orders the
  brief and re-ranks search's note hits; notes below the cold line leave the brief but stay searchable and are
  never deleted. `remember(importance=1-5, pin=true)`, `note(id, "pin"|"unpin")`: pinned notes head every
  brief. `note(id, "confirm")` re-stamps a note's hashes to the current code and clears its ⚠.
- **Per-symbol staleness.** Every outline symbol's span is hashed; a summary carries the symbol map it was
  written against, so an edited file reports "2 of 31 symbols changed: Store.index, Store.search; likely still
  valid for the rest". Note refs may be `path#Symbol`, flagged only when that symbol's span moves.
- **Brief layout for how models read.** Blockers, pinned notes and the handoff's *Next* at the head; pitfalls
  (fresh refs first) and a one-line "do first" at the tail; context in the middle, which is what gets trimmed
  when the budget is exceeded. A handoff without a next step is answered with the open todos.
- **Who knows what.** `experts: src/ → claude (31)` in the brief, and "codex wrote 14 summaries under src/ —
  ask them" when `file_summary` has nothing for a file.
- **Near-duplicate hint** on `remember` (64-bit SimHash over word 1–3-gram shingles, `memdex/simhash.py`) and
  **key expansion** for search (`Store.index` → "store index", cited paths and symbols in a note's key,
  `memdex/keys.py`).
- `memdex claim --exclusive` makes a claim a lock (refused while another agent overlaps, expires like every
  claim) and `--force` records it anyway with a note. `memdex claim` now exits 1 when refused, so scripts can
  react.
- `memdex hook install` writes a git `pre-commit` hook that refuses a commit staging a file another agent has
  locked; advisory claims only print a note. `MEMDEX_ALLOW_LOCK=1` skips the check.
- `memdex skills [list|find|show|scan|share]`: the skill registry from the CLI, so a shell-only agent can find
  the skills this machine's agents share and follow one.
- `memdex note <id> --confirm|--pin|--unpin`: reconsolidate a note against the current code, or pin the few
  facts every session must see. `memdex remember --importance 1-5 --pin` sets ranking weight at write time.
- `memdex stats` now reports the usage signal: summaries served fresh, notes read by a later session, pinned and
  cold tiers, and the skill registry size. A note below the cold line is still stored and searchable — it just
  stops spending brief budget.
- README/README.ko: "How memdex ranks and forgets" (activation, pinned core, cold tier, reconsolidation,
  per-symbol staleness, SimHash near-duplicate hints).

### Changed
- `project_brief` is laid out head/middle/tail as above; `search` output marks pinned notes and ends stale
  hits with the confirm-or-supersede hint.
- `memdex note <missing id>` exits 1 instead of 0, so scripts can react.

### Fixed
- Cold indexing was O(n^2): the FTS delete filtered on UNINDEXED columns, a full table scan per file.
  `fts_map` (schema v3) maps `(src, ref, scope)` to the FTS row id, so the delete hits one row.
  Measured on a 5,000-file synthetic tree: **96.8 s → 2.5 s** (39x); on a real 1,382-file Godot repo:
  **62.0 s → 1.5 s** (41x). Peak RSS stayed at ~30 MB; warm re-index is unchanged (0.3 s).
- `index()` commits every 50 files instead of holding the single writer slot for the whole scan, so another
  agent's write does not fail with `database is locked` while a large tree is being indexed.
- `memdex serve` exits when the client closes its end instead of lingering with the database open.

## [0.2.5] - 2026-11-01

### Fixed
- The README says every tool has a CLI command; `where_is` and `note` were the two that did not. Added
  `memdex where_is <symbol>` and `memdex note <id> [--archive]`, plus a test that keeps the list honest.
- `--db` now works after the subcommand as well as before it (`memdex doctor --db X`), which is where most
  people type it.

## [0.2.4] - 2026-11-01

### Added
- README demo GIF: two agents (Claude + Codex) on one checkout going claim → inbox → handoff without
  touching the same file. Recorded from real CLI output; the generator is in
  [`docs/brand/demo/`](docs/brand/demo/).

## [0.2.3] - 2026-11-01

### Added
- Brand identity **Ledger Ribbon**: logo (SVG + PNG, light and dark grounds), design tokens and a 13-page
  guidelines PDF under [`docs/brand/`](docs/brand/). Both READMEs now carry the logo and a colour/type summary.

## [0.2.2] - 2026-11-01

### Fixed
- Tool inputs are validated instead of stored blindly: `remember` needs a title, `post` needs a message,
  `handoff` needs at least one non-empty field, and `claim` accepts only paths inside the project
  (Windows separators and `./` are normalised; outside paths are reported and dropped).
- A saved file summary longer than 4,000 chars is trimmed, and the reply says so — a summary that long
  defeats the token saving it exists for.
- `memdex bench` prints small files in bytes (`779 B`) instead of a misleading `0.0 KB`.

## [0.2.1] - 2026-11-01

### Changed
- README carries the `mcp-name: io.github.ChoYugyeong/memdex` marker, which the MCP Registry checks
  against the PyPI package to verify ownership.
- `server.json` validates against the current `2025-12-11` registry schema (no field changes needed).

## [0.2.0] - 2026-11-01

### Added
- `memdex bench`: measures how many tokens the outline map saves on a real checkout (`--top`, `--json`).
  Answers "how much does this actually save?" with the user's own repository.
- `memdex prune`: drops index and search rows for project directories that no longer exist, then VACUUMs
  (`--dry-run`, `--all` to also remove notes/messages/claims of missing projects, `--no-vacuum`).
- `memdex doctor`: database path and size, schema version, writability, whether the current project is
  indexed, and which optional integrations (Kensaku, Ollama) are on. Exit code 1 when something must be fixed.
- Database schema versioning through `PRAGMA user_version`. Databases from before versioning are upgraded in
  place; a database written by a newer memdex is refused with an explanation instead of being corrupted.
- `project_brief` and `memdex brief` are capped at 4,000 chars (`--max-chars 0` lifts the cap); the
  `session-start` hook uses the same budget.
- Outlines for 10 more languages: Elixir, Clojure, Zig, Julia, R, Haskell, Groovy, Protobuf, GraphQL and SQL.
- Unicode BOMs are stripped when a file is read, so a BOM-prefixed first line still yields a symbol.
- README "Limits", "Measure it on your repo" and "Maintenance" sections; PyPI releases through Trusted
  Publishing; CHANGELOG and CONTRIBUTING.

### Changed
- Per-language regexes are compiled once per process instead of once per file.

## [0.1.0] - 2026-11-01

First public release.

### Added
- MCP server over stdio with no dependencies (`initialize`, `ping`, `tools/list`, `tools/call`).
- Content-hash file summary cache: summaries are keyed to the file's sha256 and shared across worktrees.
- Incremental index that re-reads only files whose size or mtime moved.
- Outlines and a symbol map for 30+ languages (Python via `ast`, others via per-language regexes).
- `read_snippet`: bounded reads around a query or a line.
- Notes (`note`, `decision`, `pitfall`, `todo`, `handoff`) linked to files and flagged when those files change.
- Agent coordination: `post`/`inbox` messages, expiring `claim`s with overlap warnings, `handoff`.
- Hybrid search: FTS5 trigram plus optional Ollama embeddings, merged with reciprocal rank fusion.
- Optional bridge to [Kensaku](https://github.com/yjid/kensaku) for whole-machine content search.
- CLI covering every tool, plus `index`, `export`, `config`, `stats` and a `hook session-start` entry point.
- Tests on Linux, Windows and macOS with Python 3.9 and 3.13, including a real multi-process concurrency suite.

[Unreleased]: https://github.com/ChoYugyeong/memdex/compare/v0.5.4...HEAD
[0.5.4]: https://github.com/ChoYugyeong/memdex/releases/tag/v0.5.4
[0.5.1]: https://github.com/ChoYugyeong/memdex/releases/tag/v0.5.1
[0.5.0]: https://github.com/ChoYugyeong/memdex/releases/tag/v0.5.0
[0.4.2]: https://github.com/ChoYugyeong/memdex/releases/tag/v0.4.2
[0.4.0]: https://github.com/ChoYugyeong/memdex/releases/tag/v0.4.0
[0.1.0]: https://github.com/ChoYugyeong/memdex/releases/tag/v0.1.0
