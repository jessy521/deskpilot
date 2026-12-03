# Architecture

## Decisions (v0, personal tool)

| Area | Choice | Why |
|---|---|---|
| Product shape | Personal tool: one admin user, many laptops | Ship fast; the schema already has `user_id`, so going multi-user later is a migration, not a rewrite |
| App backend | **Go** | Single static binary, roughly 15 MB RAM, very good at long-lived WebSockets. LiveKit is written in Go, so its token SDK is first-class. Swappable: everything talks through `protocol/`, so a NestJS port only has to honour the same contract |
| Database | SQLite (pure-Go driver) | No extra service for a personal tool. Swap for Postgres or Mongo when multi-user |
| Desktop agent | Python 3.11+ | LiteLLM, livekit-rtc, mss and pyautogui are all Python |
| LLM | LiteLLM `Router` over free tiers: Gemini Flash → Groq → Ollama | Free setup, automatic fallback on rate limits |
| Screen streaming | LiveKit (Cloud free tier now, self-host later) | Handles signaling, TURN/NAT traversal and SFU; Flutter and Python SDKs |
| Mobile | Flutter | Your existing stack |
| Desktop OS | macOS first | Tools are behind an OS abstraction so Windows/Linux can be added |

### Go vs Node: the short version
For this backend, the work is holding open sockets, routing small JSON messages, and minting tokens. Go does that with less memory and gives you a single binary to deploy on a $5 VM. Node/NestJS would be faster to write if your team is TS-heavy. Both are fine. The backend is about 500 lines either way, and the protocol is the real contract.

## Components

### 1. Mobile app (`mobile/`)
- **Auth:** log in with the admin password and get a JWT, stored in secure storage.
- **Devices:** list paired laptops with online status; "Pair new laptop" shows a 6-digit code.
- **Session screen:** live screen view (LiveKit video track) on top, chat below.
- **Approvals:** a modal sheet appears when the agent wants to run a risky action.
- **Controls:** stop agent, toggle screen stream, toggle take-over (v1).

### 1b. Browser client (`web/`)
- React + TypeScript (Vite), served by the backend at `/app` (`DP_WEB_DIR`); nothing to install on the viewer.
- A paired client like the phone: its own WebCrypto X25519 key (non-extractable, IndexedDB), the same
  `/ws/phone` protocol and E2EE, the same LiveKit screen with the per-session key.
- Sign in → your computers → open one: the live screen with sound, and take-over with mouse and keyboard
  (Mac ⇄ Windows shortcut mapping, full screen with Keyboard Lock). Chat, approvals and files come later.
- `make web-dev` runs it against a local backend; `LAPWING_SERVER=https://… npm run dev` against a real one.

### 2. App backend (`backend/`)
| Endpoint | Who | Purpose |
|---|---|---|
| `POST /api/auth/login` | phone | password → user JWT |
| `POST /api/pairing/start` | phone (JWT) | creates a 6-digit code (5 min TTL) |
| `POST /api/pairing/complete` | desktop | code + device name → long-lived device token |
| `GET /api/devices` | phone | list devices + online state |
| `DELETE /api/devices/{id}` | phone | revoke a laptop |
| `POST /api/livekit/token` | phone / desktop | room = `device-{id}`; desktop may publish, phone subscribe-only |
| `GET /ws/phone?device_id=` | phone (JWT) | control channel to one device |
| `GET /ws/device` | desktop (device token) | control channel |

The **Hub** keeps `device_id → desktop conn` and `device_id → set of phone conns`, and forwards envelopes between them. It never interprets agent content beyond routing and logging the message type.

### 3. Desktop agent (`desktop/`)
```
deskpilot_agent/
  __main__.py        CLI: setup | pair | run
  config.py          ~/.deskpilot/config.yaml + Keychain secrets
  connection/        WS client with reconnect + heartbeat
  agent/llm.py       LiteLLM Router (fallbacks across free providers)
  agent/loop.py      tool-calling loop, streams deltas, honours cancel
  agent/prompts.py   system prompt
  tools/             shell, files, apps, screenshot; each declares risk level
  approvals.py       asks phone, awaits approve/deny with timeout
  stream/screen.py   mss capture → LiveKit VideoSource (screenshare track), take-over input
  stream/worker.py   runs screen.py in its own process (JSON lines over stdin/stdout)
  stream/process.py  starts/stops that process; restarts it if it crashes, so chat stays up
  setup/wizard.py    first-run: detect Ollama, collect free keys, test tool call
```

### 4. LiveKit
- Room per device: `device-<id>`.
- The desktop publishes the `screen` track only while a phone is watching (`stream.start`/`stream.stop`), which saves CPU and bandwidth.
- Defaults: 1280px wide at 10 fps, adaptive. Use LiveKit Cloud's free tier in dev; `infra/docker-compose.yml` has a self-hosted LiveKit for later.

## Main flows

**Pairing**
1. Phone calls `POST /pairing/start` and gets code `482913`.
2. Desktop runs `lapwing pair --code 482913` → `POST /pairing/complete`, receives a device token, and stores it in the Keychain.
3. The device shows up in the phone's list.

**Task**
1. Phone sends `chat.user` "zip my Downloads/pdfs folder".
2. Hub forwards it to the desktop. The agent loop calls the LLM with tools.
3. The LLM asks for `run_shell`. That tool's risk is `high`, so the agent sends `approval.request`.
4. Phone shows Approve/Deny; the user approves, and `approval.response` goes back.
5. The tool runs, then `tool.result` (summary) is sent and the loop continues. `chat.agent.delta` messages stream, and `chat.agent.done` ends the task.
6. Throughout, the phone watches the live screen.

**Out of network:** both sides dial out (WSS to the backend, WebRTC via LiveKit TURN), so there's no port forwarding and NAT and mobile data work.
