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
