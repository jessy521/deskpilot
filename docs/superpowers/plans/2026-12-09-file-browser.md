# File browser: implementation plan

Design: [file browser design](../specs/2026-12-09-file-browser-design.md) (approved 2026-12-09).
Order of the remaining browser work: file browser → pair a browser with the phone → passkeys + auto-lock →
history → several computers at once → multiple displays.

## Steps

### 1. Agent: listing and places (`browse.py`)
- `Browser(send, transfers)`; `handle(type, payload, client)` for `fs.places` and `fs.list`, replies sealed to
  that client only (`to=[client]`).
- `places(rules)`: full access → Home, Desktop, Documents, Downloads that exist, plus other Windows drives;
  with rules → each folder named at `view` or above, short name.
- `listing(path, rules)`: resolve, `policy.require(path, "view", client)`, entries filtered like `ListDir`
  (`allows` or `opens_inside`), folders first then names case-insensitive, at most 1,000 + `more`, `parent`
  (null at a place's top), `can: {read, write, delete}`; filesystem work in `asyncio.to_thread`.
- `runtime.py` routes `fs.*` to it; guests stay out (`GUEST_ALLOWED` unchanged).
- Tests (`tests/test_browse.py`): places both ways; order, limit, hidden entries, `can`; `..` and link escapes;
  blocked paths; refusals counted toward the pause; guest refused.

### 2. Agent: download, upload into a folder, changes
- `fs.get`: `require(read)`, `fs.result` first, then `transfers.send_file(path, to=[client])`.
- `transfer.py`: `file.offer` with `dir` → `require(dir, "write")`, saves there with `unique_path`; without
  `dir` today's inbox.
- `fs.mkdir`, `fs.rename` (same folder; refuse an existing name; `name` must equal `safe_name(name)`),
  `fs.trash` (`write` + rule's `delete`; `send2trash`); each change and refusal audited.
- Add `send2trash` to `pyproject.toml`, the lock and the Windows build.
- Tests: each allowed and refused; name clashes; bad names; upload into an allowed and a refused folder; trash
  (send2trash mocked).

### 3. Web: requests (`browse.ts`)
- `BrowseClient(send)`: `places()`, `list(path)`, `get(path)`, `mkdir`, `rename`, `trash` → promises matched by
  `req`, 15 s timeout, plain errors; `onMessage(m)` hook from `Session`.
- Helpers: breadcrumb from `path` + places, sort, short dates, `joinName`.
- `files.ts`: `sendFile(file, dir?)` passes `dir` in `file.offer`.
- Tests (`browse.test.ts`): reply matching, timeout, out-of-order replies, breadcrumbs, upload offer carries `dir`.

### 4. Web: the panel (`Files.tsx`)
- Session top bar: **Files** button; right-hand panel with **Chat | Files** tabs (remembers the last one).
- Places chips, breadcrumb, list (icon, name, size, modified); folder → open, file → download if `can.read`.
- Toolbar by `can`: Upload (picker + drag onto the panel), New folder; per row ⋯: Rename, Move to Trash
  (confirm dialog). Progress from `FileTransfers`; reload after an upload or change; "Nothing here."
- Errors in the panel; "isn't there any more" reloads.
- Tests: button visibility per `can`; empty state.

### 5. Docs, deploy, real test
- `PROTOCOL.md` (`fs.*`, `file.offer.dir`), `SECURITY.md` (folder rules govern the file browser).
- Deploy the web app (ask first); restart the Mac agent; rebuild the ASUS.
- By hand: Mac with a full-access browser and with a restricted one (view-only folder: names, no download;
  read folder: download, no upload; write with/without delete); ASUS: drives as places, Recycle Bin.
