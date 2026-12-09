# Pair a browser with the phone: implementation plan

Design: [pair a browser with the phone](../specs/2026-12-09-pair-browser-with-phone-design.md) (approved
2026-12-09). Order of the remaining browser work: pair a browser with the phone → passkeys + auto-lock →
history → several computers at once → multiple displays.

## Steps

### 1. Server: the mailbox (`backend/internal/pairing/requests.go`)
- `Requests` (in memory, mutex): `Create(userID) (id, expires)`, `Answer(id, device store.Device, a Answer)`,
  `Wait(ctx, id, userID, after int, wait)` → `{answers, expired}`; a waiter channel woken on each answer;
  10-minute expiry, swept on access; ≤3 open per user; ≤20 answers; one answer per device.
- `Answer{DeviceID, Name, LaptopPub, MAC}`: `LaptopPub` 32 bytes and `MAC` 32 bytes (base64), `Name` clipped.
- `httpapi`: `POST /api/pairing/requests` (user, rate-limited per user and IP), `GET
  /api/pairing/requests/{id}?after=n` (user, owner only, 25 s long-poll), `POST
  /api/pairing/requests/{id}/answer` (device token; the device's owner must own the request).
- Tests: lifecycle; another user can't read or answer; a device answers once; limits; expiry; the long-poll
  returns early on an answer.

### 2. Agent: `browser.add` (`pair.py`, `runtime.py`, `e2ee.py`)
- `e2ee.intro_mac(secret, request, laptop_pub, browser_pub)` = HMAC(secret, `b"intro|"` + transcript).
- `e2ee.Phone` gains `added_by: str = ""`, `added_by_name: str = ""` (old files still load).
- `pair.add_browser(settings, phone, p, http)`: validate; refuse non-phones and paused phones
  (`policy.for_phone`); if the key is already paired, answer the mailbox again and say "already added";
  else derive the key, `policy.change(pid, copy of the phone's rules, unpaused)`, save as `kind=browser`
  with `added_by`, audit, log `browser added by <phone>: <name>`, then POST the answer (device token).
- `runtime.py`: `browser.add` → background task; replies `browser.added {name, already}` or
  `browser.refused {error}` to that phone only. A paused phone is refused inside `add_browser` (not via
  `PAUSED_REFUSES`) so it gets a clear reason. Guests never reach it (`GUEST_ALLOWED` unchanged).
- Panel Devices list shows "added by <name>"; the macOS app and the Windows tray turn the log line into a
  notification.
- Tests: refused for browser / guest / paused phone; rules copied, not more; already paired; MAC and key
  match fixed test vectors (shared with the web tests); the mailbox POST (httpx mocked); bad fields.

### 3. Web: Use my phone (`pair.ts`, `PairDialog.tsx`, `api.ts`)
- `api.ts`: `createIntro()`, `waitIntro(id, after)`.
- `pair.ts`: `introMac`, `introLink(server, id, pub, secret, name)`, `acceptIntro(answer, secret, id)` → checks
  the MAC, derives the key, `saveComputer`; returns the name or throws on a bad MAC.
- `PairDialog`: a third way, **Use my phone**: QR (the existing QR helper), "Waiting for your phone…", the
  computers added so far, "The code expired" + **Make a new code**, **Open my computers**; stops polling when
  closed.
- Tests: `introMac`/pair key equal the Python vectors; a bad MAC is refused; answers one by one; expiry.

### 4. Phone app: Add a browser (`mobile/lib`)
- `core/pairing.dart`: parse `lapwing://add-browser?…` (v, u, r, k, x, n), same-server check.
- `features/pairing/add_browser_sheet.dart`: scanner (from `pair_sheet.dart`), then the computer picker
  (paired computers with online state from `/api/devices`; offline greyed), **Add**, per-computer results.
- For each ticked computer: a short-lived `ControlSocket`, send `browser.add`, wait ≤15 s for
  `browser.added` / `browser.refused`, close.
- Devices screen ⋮ → **Add a browser**.
- Tests: link parsing (valid, wrong scheme, wrong server, bad lengths); the result wording.
- Build and install on the iPhone (free signing: needs re-installing every 7 days).

### 5. Docs, deploy, real test
- `PROTOCOL.md` (the QR, the mailbox endpoints, `browser.add` / `browser.added` / `browser.refused`),
  `SECURITY.md` (why the server can't swap keys; rules capped at the phone's).
- Deploy the backend and web (ask first, back up first); restart the Mac agent; rebuild the ASUS.
- By hand: on the ASUS, a fresh Chrome profile → Use my phone → iPhone adds it to the MacBook and vivobook;
  each computer notifies and lists "added by iPhone"; the browser opens both; its rules match the phone's;
  a paused phone is refused; an expired code says so.
