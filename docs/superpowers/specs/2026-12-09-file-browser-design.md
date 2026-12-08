# File browser (browser client) — design

Date: 2026-12-09. Phase B, after invites. Approved in conversation.

## Why

Today a browser (and the phone) can send a file to the computer, where it always lands in `~/Downloads/Lapwing`,
and can get a file only by asking the AI in chat. The file browser lets you look through the computer's
folders yourself and download, upload, rename, make folders and move things to the Trash: instantly, with no
AI involved, and only where that browser's folder rules allow.

## Scope

In: a Files panel in the browser client; direct `fs.*` messages handled by a new agent module; uploads into a
chosen folder. Browser only: the agent side is client-agnostic, so the phone app can use it later unchanged.

Out (this round): previews, downloading folders, moving between folders, search, the phone app, guests.

## Approach

A new agent module, `desktop/deskpilot_agent/browse.py`, answers `fs.*` messages straight from disk, after
checking the sender's folder rules with the existing `policy` functions. No LLM, no agent tools. Rejected: going
through the agent's chat tools (slow, costs tokens, needs AI keys); a separate file server (a second channel to
secure).

## Protocol

All inside `e2ee.msg`, client → desktop, each with a `req` id; replies desktop → that client only.

| request | does | needs | reply |
|---|---|---|---|
| `fs.places {req}` | starting points | – | `fs.places {req, places: [{name, path}]}` |
| `fs.list {req, path}` | a folder's contents | view | `fs.list {req, path, parent, can: {read, write, delete}, entries: [{name, dir, size, mtime}], more}` |
| `fs.get {req, path}` | download a file | read | `fs.result {req, ok, error?}`, then the existing `file.offer…file.done` transfer to that client |
| `file.offer {…, dir?}` | upload into `dir` (default `~/Downloads/Lapwing`) | write on `dir` | existing `file.accept`/`file.reject` |
| `fs.mkdir {req, path, name}` | new folder in `path` | write | `fs.result {req, ok, error?, path?}` |
| `fs.rename {req, path, name}` | rename within its folder | write | `fs.result {req, ok, error?, path?}` |
| `fs.trash {req, path}` | move to the Trash / Recycle Bin | write + delete | `fs.result {req, ok, error?}` |

Details:
- **Places.** Full access: Home, Desktop, Documents, Downloads that exist, plus any other folder in
  `Settings.allowed_roots` (by default only Home, so no other drives). With rules: each folder a rule names at
  `view` or above, by its short name (`~/Work` → Work), except folders inside another such folder.
- **List.** Folders first, then files, by name (case-insensitive). At most 1,000 entries, `more: true` past
  that. Entries the rules hide aren't listed (as `ListDir` does: a hidden folder with an allowed folder inside
  it still is). Dotfiles are listed like any other name. `parent` is null at a place's top. `can` says what the
  rules allow in this folder, so the panel shows only those buttons.
- **Paths** are absolute, as the computer gives them; the browser never builds one except `path + name` for
  new names, and the agent checks every one: resolved (`..`, links judged by where they point), then
  `policy.require(path, need, client)`; `Settings.blocked_paths` stay off-limits. `name` must be a plain name
  (`transfer.safe_name` rules; refused, not rewritten, if it differs).
- **Never overwrite.** Upload uses `unique_path` (`name (2).ext`); mkdir and rename refuse an existing name.
- **Trash** uses the `send2trash` package (Mac Trash, Windows Recycle Bin). Never a permanent delete.
- **Download** reuses `FileTransfers.send_file(path, to=[client])` (chunked, acked, SHA-256 checked; up to
  200 MB). `fs.result` comes first so the panel can say "Downloading…" or show the error.
- Refusals count toward the automatic pause like any other refusal; every change (upload, mkdir, rename,
  trash) and refusal goes to the existing audit log.
- Guests: `fs.*` stays out of `GUEST_ALLOWED`; a guest's `file.offer` is already dropped.

Errors are plain sentences from the agent, e.g. "This browser may only see names in Documents, not open
them." or "That file isn't there any more." (the panel then reloads the folder).

## Browser panel

- A **Files** button (folder icon) in the session's top bar, for paired browsers only. The right-hand panel
  gets two tabs, **Chat | Files**, sharing the slot the chat panel uses today; the panel remembers the last tab.
- Files tab: places as chips at the top; a breadcrumb for the current folder; the list (icon, name, size, date
  modified). Click a folder to open it; click a file to download it (if `can.read`).
- Toolbar, each only when `can` allows: **Upload** (file picker; also drag files onto the panel), **New
  folder**, and per row (hover menu or ⋯): **Rename**, **Move to Trash** (asks first, names the item).
- Transfers show in the panel with progress, using the existing `FileTransfers` UI state; a finished upload
  reloads the folder.
- Downloads are saved by the browser like today's received files.
- Empty folder: "Nothing here." Folder with only hidden items: same text (it doesn't say things are hidden).

Code: `web/src/browse.ts` (requests, reply matching by `req`, timeouts, pure helpers like sorting and
breadcrumbs) and `web/src/Files.tsx` (the panel); `Session.tsx` hosts the tabs; `files.ts` gains the optional
`dir` on uploads.

## Agent code

- `browse.py`: `Browser(send, transfers)` with `handle(type, payload, client)`, one function per request,
  `places(rules)`, `listing(path, rules)`; all filesystem work in `asyncio.to_thread`.
- `transfer.py`: `file.offer` accepts `dir` (policy-checked `write`, else today's inbox).
- `runtime.py`: routes `fs.*` to `Browser.handle`.
- `pyproject.toml` / Windows build: add `send2trash`.
- Docs: `PROTOCOL.md` (the table above), `SECURITY.md` (folder rules now also govern the file browser).

## Testing

- Agent (`tests/test_browse.py`): places with full access and with rules; list order, limit, hidden entries,
  `can`; get/mkdir/rename/trash allowed and refused; `..` and link escapes; blocked paths; name clashes;
  bad names; upload into a folder and into a refused folder; refusals counted; guests refused.
- Web: `browse.test.ts` (reply matching, timeouts, breadcrumbs, sorting) and panel button visibility.
- By hand: the Mac with a full-access browser and with a restricted one (view-only folder: names but no
  download; read folder: download but no upload), then the ASUS (drives as places, Recycle Bin).
