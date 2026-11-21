# Control protocol (v1)

Every WebSocket frame is a JSON **envelope**:

```json
{ "v": 1, "type": "chat.user", "id": "uuid", "ts": 1732100000000, "session_id": "uuid", "payload": { } }
```

JSON Schemas live in `protocol/schemas/`. Bump `v` on breaking changes.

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
| `ping` / `pong` | both | `{}` |
| `error` | any | `{code, message}` |

| `e2ee.hello` | phone → desktop | `{pub, hid}` start key setup (X25519 public key) |
| `e2ee.offer` | desktop → phone | `{pub, hid}` Mac's key; both now show the same 6-digit code |
| `e2ee.key` / `e2ee.denied` | desktop → phone | `{box, hid}` device key sealed for this phone / `{reason, hid}` |
| `e2ee.msg` | both | `{c}` = base64(nonce ‖ AES-GCM(`{type, payload, session_id, _id, _ts}`)) — any message above, encrypted |

Rules:
- Once encryption is on, everything except `device.status`, `ping`/`pong` and the `e2ee.*` setup messages
  travels inside `e2ee.msg`, and take-over input on LiveKit is sealed the same way (see docs/SECURITY.md).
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
| `scroll` | `{dx, dy}` in pixels |
| `text` | `{s}`: unicode text |
| `key` | `{k, mods: [cmd, shift, alt, ctrl]}` |
| `input_state` (desktop → phone) | `{on, allowed, trusted, w, h}`: `trusted` = macOS Accessibility granted |
