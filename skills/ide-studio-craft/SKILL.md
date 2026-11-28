---
name: ide-studio-craft
description: Reverse-engineered desktop IDE UX, direct manipulation, context menus, multi-model AI controls, and packaging rubric for Memdex Studio and similar Electron/WebView coding tools. Use when designing, auditing, or upgrading Studio layouts, context menus, resizable detail windows, composer flows, skill browsers, or Windows builds.
---

# IDE Studio Craft (Reverse-Engineered AI IDE Rubric)

Use this rubric when improving Memdex Studio (`studio/`, `memdex/board_assets/`, `memdex/studio_*.py`) or reviewing desktop AI IDE workflows. Every pattern below is distilled from native AI IDEs (VS Code, Cursor, Antigravity IDE, Zed, JetBrains, Linear) and adapted for Memdex's zero-dependency, CSP-strict, XSS-proof architecture.

## 1. Context Menus (`contextmenu` Everywhere)

Users expect right-clicking any entity in a desktop IDE to expose its direct actions immediately — never hide common edits behind 3 clicks.

| Surface | Required Right-Click Actions |
|---|---|
| Participating AI chip / Model tab | Edit model variant (focused on **that exact AI**), Solo this AI, Toggle participation, Connect/Update API key, Edit custom model name/ID/URL, Pin/Hide tab, Copy model ID, Remove custom model |
| Message / Transcript entry | Copy message text, Copy code block (when over `.code-card`), Quote into composer (`>`), Reply/Continue from message, Retry failed model, Copy `#id` |
| Chat list / Feed row | Open conversation, Copy subject, Copy `#id`, Filter by sender |
| Explorer Task / Session node | Filter messages, Open task in Review Studio (QA), Copy `#id` & title |
| Composer / Editable inputs | Cut, Copy, Paste, Select All, Attach project file (`@`), Insert prompt template (`/`), Clear draft |

Implementation rules:
- One singleton accessible menu (`role="menu"`, `role="menuitem"`), clamped strictly inside the viewport (`Math.min(x, innerWidth - w - 8)`).
- Full keyboard support: `ArrowDown` / `ArrowUp`, `Enter`, `Escape`, click-outside dismissal, and focus restoration.
- Never use `innerHTML`; construct menu rows purely with `document.createElement` and `textContent`.

## 2. Direct-Manipulation Layout & Resizable Detail Windows

Every split pane and detail dialog should obey physical drag ergonomics:
- **Pane splitters**: vertical splitters between Explorer ↔ Feed, Feed ↔ Reader, and QA Controls ↔ QA Results; horizontal splitters on the top edge of the Integrated Terminal AND the top edge of the Inline Composer.
- **Double-click to reset**: double-clicking any splitter or modal title bar snaps width/height/position back to clean defaults.
- **Draggable & resizable detail dialogs**: modals (`dialog.model-dialog`, Model Details, Tab Manager, File Picker, Skills Browser) support dragging by their heading bar (`cursor: move`) and resizing via a corner grip (`nwse-resize`), clamped so the title bar never leaves the viewport.
- **Persistence**: store layout sizes, theme (`light`/`dark`), sidebar collapse state (`Ctrl+B`), and saved AI squad presets in `localStorage` with `try/catch`.

## 3. Keyboard-First Command Palette & Inline Triggers

- **Command Palette (`Ctrl+K` / `Ctrl+Shift+P`)**: unified fuzzy search over Projects, Views, Models/Tabs, Skills Browser (`Ctrl+Shift+S`), New Chat (`Ctrl+N`), Sidebar (`Ctrl+B`), Terminal (`Ctrl+\``), Theme, Pause, and Language.
- **Inline Composer Triggers**:
  - `@` opens a fuzzy project-file attachment popover without touching the mouse.
  - `/` at line start opens structured prompt templates (`/review`, `/fix`, `/explain`, `/test`, `/handoff`).
- **Status Bar**: bottom footer shows live connection state, project status, clickable keyboard shortcut hints, and Studio version.

## 4. Multi-Model & Participating AI Ergonomics

- Clicking or right-clicking a specific AI chip must open Model Details targeting **that exact AI** (never silently defaulting to participant index 0).
- Support one-click **AI Squad Presets** (save/apply/delete participating AI groups) and **Solo switch** for fast comparison vs focused iteration.
- Prefer current frontier models (`gemini-4-carbon`, `gemini-4-argon`, `gemini-4-hydrogen`, `gemini-3.8-flash`, `gemini-3.5-flash-lite`, `gemma-4-31b-it`, Antigravity `antigravity-preview-09-2026`) and native Interactions API (`v1`/`v1beta` `steps` schema); never surface deprecated `gemini-2.5-*`/`2.0-*`/`1.5-*` models in curated catalogs.

## 5. Safe Rich Rendering & Skill Trust Boundary

- Render Markdown headings, inline code, bold, lists, quotes, fenced code cards with one-click Copy buttons, and color-coded unified diffs (`+` green, `-` red, `@@` accent) using pure DOM nodes — zero `innerHTML`, CSP `default-src 'none'`.
- Skills browser in Studio may list metadata, approval badges, SHA-256 hashes, and hazard warnings, and may insert **approved** skill rubrics into chat; **unapproved skill bodies must remain withheld** until approved interactively via `memdex skills approve <name>`.

## 6. Windows Packaging & Launch Verification

- Verify `node --check` on every `.js` and `.cjs` asset before packaging.
- Lazy-load `ctypes` in DPAPI credential helpers so `studio_rpc --help` starts cleanly without eager `libffi` loading.
- Verify ZIP SHA-256 checksum matches `.zip.sha256`.
- **Windows Integrity Trap**: directories modified inside a Low-Integrity sandbox inherit `Mandatory Label\Low Mandatory Level`, which causes Electron/Chromium to crash with `0x80000003` if launched in place. Always test/launch by extracting the ZIP into a normal Medium-Integrity directory (`%LOCALAPPDATA%\Memdex-Studio` or `%TEMP%`) and verify `icacls` has no `Low Mandatory Level`.
