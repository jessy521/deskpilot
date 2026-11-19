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
| `chat.agent.done` | desktop → phone | `{text, model}` (final message) |
| `agent.status` | desktop → phone | `{state: idle\|thinking\|running_tool\|waiting_approval\|error, detail?}` |
| `agent.cancel` | phone → desktop | `{}` |
| `tool.call` | desktop → phone | `{call_id, name, args, risk}` (informational) |
| `tool.result` | desktop → phone | `{call_id, ok, summary}` |
| `approval.request` | desktop → phone | `{call_id, name, args, risk, reason}` |
| `approval.response` | phone → desktop | `{call_id, approved, remember?: bool}` |
| `stream.start` / `stream.stop` | phone → desktop | `{}` (start/stop publishing the screen) |
| `ping` / `pong` | both | `{}` |
| `error` | any | `{code, message}` |

Rules:
- The backend routes on `type` only. It may drop unknown types from untrusted sides.
- When several phones are connected to one device, every phone receives desktop → phone messages.
- An `approval.request` with no response within 120 s counts as **denied**.
