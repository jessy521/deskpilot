# Control protocol (v1)

Every WebSocket frame is a JSON **envelope**:

```json
{ "v": 1, "type": "chat.user", "id": "uuid", "ts": 1732100000000, "session_id": "uuid", "payload": { } }
```

JSON Schemas live in `protocol/schemas/`. Bump `v` on breaking changes.

**Clients.** A computer is reached by paired *clients*: the phone app and the browser client (`web/`, served at
`<server>/app`). Both speak exactly this protocol over `/ws/phone`, with their own key; "phone" in the tables
below means either. The computer records each client's kind (`phone` or `browser`) when it pairs; the server
doesn't need to know. A browser pairs from a link the computer shows (Devices → Pair a browser…):
`<server>/app/pair#v=1&u=&o=&t=&x=&k=&n=`, the same fields as the phone's `lapwing://pair?…` QR, in the
fragment so the secret (`x`) and the computer's key (`k`) never reach the server.

| type | direction | payload |
|---|---|---|
| `device.status` | backend → phone | `{device_id, online}` |
| `chat.user` | phone → desktop | `{text}` |
| `chat.agent.delta` | desktop → phone | `{text}` (streamed tokens) |
| `chat.agent.done` | desktop → phone | `{text, model, options?, handover?}` (final message; `options` = tap-able replies, `handover` = reason to show a Take control button) |
| `agent.status` | desktop → phone | `{state: idle\|thinking\|running_tool\|waiting_approval\|error, detail?}` |
| `agent.cancel` | phone → desktop | `{}` |
| `tool.call` | desktop → phone | `{call_id, name, args, risk}` (informational) |
| `tool.result` | desktop → phone | `{call_id, ok, summary}` |
| `approval.request` | desktop → phone | `{call_id, name, args, risk, reason}` |
| `approval.response` | phone → desktop | `{call_id, approved, remember?: bool}` |
| `stream.start` / `stream.stop` | phone → desktop | `{}` (start/stop publishing the screen) |
| `system.lock` / `system.wake` / `system.status` | phone → desktop | `{}` lock the Mac / turn its display on / ask (no AI involved) |
| `system.status` | desktop → phone | `{action, locked}` result of the above |
| `voice.transcribe` | phone → desktop | `{id, audio, mime}` base64 voice clip (≤ 1 min AAC) to turn into text |
| `voice.text` | desktop → phone | `{id, text, engine}` or `{id, error}` — goes into the message box, not sent |
| `policy.state` | desktop → phone | this phone's permission rules: `{version, preset, full_access, paused, paused_reason, folders, apps, apps_default, can: {chat, take_over, send_files, watch, shell}}`; hidden folders and apps aren't included. Sent on `session.sync` and whenever the rules change. Shown only: the phone can't change its rules |
| `ping` / `pong` | both | `{}` |
| `error` | any | `{code, message}`; `code: paused` = the phone is paused by its permission rules (it may still sync and see its rules) |

| `e2ee.msg` | phone → desktop | `{from: phone_id, c}`; `c` = base64(nonce ‖ AES-GCM(`{type, payload, session_id, _id, _ts}`)) |
| `e2ee.msg` | desktop → phone | `{to: phone_id, c}`, one copy sealed per paired phone |
| `e2ee.reject` | desktop → phone | `{to, reason}`: the laptop doesn't know this phone's key (no content) |
| `stream.key` | desktop → phone (inside `e2ee.msg`) | `{key}` video key for this streaming session |

Rules:
- Every message type above travels **inside** `e2ee.msg`; the backend accepts nothing else from either side
  except `ping`/`pong`, and only generates `device.status` itself. Take-over input on LiveKit is
  `{f: phone_id, c}` / replies `{to, c}`, sealed with the phone's input keys. Pairing: see docs/SECURITY.md.
- The backend routes on `type` only. It may drop unknown types from untrusted sides.
- When several phones are connected to one device, every phone receives desktop → phone messages.
- An `approval.request` with no response within 120 s counts as **denied**.

## File browser

A paired client looks through the computer's folders without the agent (`desktop/deskpilot_agent/browse.py`,
`web/src/browse.ts`). Each request has a `req` id, the reply carries it back, and only the asking client gets it.
Every path is checked against that client's folder rules, `allowed_roots` and `blocked_paths` (links and `..`
resolved first); refusals count toward the automatic pause, and changes go to the audit log. Guests can't use it.

| type | direction | payload |
|---|---|---|
| `fs.places` | client → desktop / back | `{req}` → `{req, places: [{name, path}]}` (starting folders) |
| `fs.list` | client → desktop / back | `{req, path}` → `{req, path, parent, can: {read, write, delete}, entries: [{name, dir, size, mtime}], more}` (folders first, at most 1,000) |
| `fs.get` | client → desktop | `{req, path}` → `fs.result`, then the file as `file.offer … file.done` (needs read) |
| `fs.mkdir` / `fs.rename` | client → desktop | `{req, path, name}` → `fs.result {req, ok, error?, path?}` (needs write; never replaces) |
| `fs.trash` | client → desktop | `{req, path}` → `fs.result` (needs write + delete; to the Trash / Recycle Bin) |
| `fs.result` | desktop → client | `{req, ok, error?, path?}` |

Uploads into a folder: `file.offer` gains `dir` (needs write there; a clashing name becomes `name (2)`); without
`dir` files go to `~/Downloads/Lapwing` as before.

## Pairing a browser with the phone

A browser shows a QR; the phone scans it and asks its laptops to add the browser
(`docs/superpowers/specs/2026-12-09-pair-browser-with-phone-design.md`).

1. Browser (signed in): `POST /api/pairing/requests` → `{id, expires_at}` (a mailbox for 10 minutes; at most 3
   open per account). Its QR: `lapwing://add-browser?v=1&u=<server>&r=<id>&k=<browser pub>&x=<16-byte
   secret>&n=<browser name>` (base64url). The secret is never sent to the server.
2. Phone → each chosen laptop, over its encrypted channel: `browser.add {request, pub, secret, name}`. Answers,
   to that phone only: `browser.added {request, name, already}` or `browser.refused {request, error}` (sent by
   a browser or guest, the phone paused here, or bad fields).
3. The laptop keeps the browser (`kind: browser`, `added_by`) with a copy of the phone's rules, derives
   `pair_key(X25519, secret, request, laptop pub, browser pub)` as in pairing, and posts
   `POST /api/pairing/requests/{id}/answer` (device token; the laptop must be on the mailbox's account; once per
   laptop) `{laptop_pub, name, mac}` with `mac = HMAC(secret, "intro|" + transcript(request, laptop pub,
   browser pub))`.
4. Browser: `GET /api/pairing/requests/{id}?after=n` (long-poll, 25 s; 404 once expired) → `{answers:
   [{device_id, name, laptop_pub, mac}], expires_at}`. It checks each `mac` with its secret, derives the same
   key and keeps the laptop.

## Invites (guests)

Someone without an account can watch the computer (and use only the apps the invite names) from a link made at
the computer: `<server>/app/join/<invite_id>#s=&k=&d=&n=&o=&c=` (`s` 16-byte secret, `k` the computer's X25519
key, `d` device id, `n` name, `o` OS, `c` 1 if any app may be used). The server gets only the id, the SHA-256 of
the guest token and the expiry (`POST /api/invites` and `DELETE /api/invites/<id>`, device token; at most 4 h).

- Guest token = base64url(HKDF(secret, "guest token")). The guest connects to `/ws/guest?invite=&token=` (one
  connection per invite, closed at expiry) and gets video with `POST /api/guest/livekit/token {invite, token}`
  (subscribe only; identity `guest-…`).
- The guest's first message is plain: `guest.join {pub, name, mac}`, mac = HMAC(secret, "guest|" ‖
  transcript(invite_id, computer_pub, guest_pub)). The server stamps `invite` on it (and on everything a guest
  sends) and passes it to the computer.
- The computer checks the mac, asks the person there (Let in / Deny, 60 s), and on yes saves the guest as a
  temporary client (kind `guest`) with the invite's rules, then sends `guest.admitted {expires, control, apps}`
  inside `e2ee.msg`. No: `e2ee.reject {to, invite, reason}` and `guest.close {invite}`.
- Pair key with a guest: as for phones, with the invite id as the offer id. A guest may send only `stream.start`
  and `stream.stop` (and take-over input to the apps it may use); the computer drops anything else.
- Routing: a desktop message that carries `invite` goes only to that invite's guest; messages without it go
  only to phones and browsers. `guest.close {invite}` (desktop → backend) ends the guest's connection; the
  backend sends `guest.left {invite}` to the computer when a guest disconnects.
- It ends at expiry, on Stop (panel, `lapwing invite --stop`, the menu bar / tray bar), or when the guest
  leaves; the computer then removes the guest's key and restarts the video with a new key.

## Take-over input (LiveKit data channel)

While the screen stream is up, the phone sends input on the LiveKit **data channel**
(topic `input`), not the backend WebSocket, so taps have video-like latency. The desktop
accepts it only from `phone-*` participants and replies on topic `input_state`.
Coordinates are normalized (0..1) to the streamed display. See
`desktop/deskpilot_agent/stream/control.py` for the full list.

| `t` | payload |
|---|---|
| `hello` | ask for `input_state` |
| `ctl` | `{on}`: enter/leave control mode (desktop shows "being controlled") |
| `click` | `{x, y, b: left\|right, n}`: one press; `n` = click state (2 = second click of a double-click) |
| `down` / `move` / `up` | `{x, y}`: drag (moves are sent lossy) |
| `scroll` | `{dx, dy}` in pixels, the direction the fingers moved (`dy > 0`: content moves down, towards the top). A browser flips its wheel deltas to this |
| `text` | `{s}`: unicode text |
| `key` | `{k, mods: [cmd, shift, alt, ctrl]}`; `k` is a letter, digit, punctuation, `enter tab space backspace escape delete home end pageup pagedown left right up down f1…f12` |
| `input_state` (desktop → phone) | `{on, allowed, trusted, w, h}`: `trusted` = macOS Accessibility granted |
