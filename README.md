# Lapwing

Chat with your laptop from your phone. An AI agent on the laptop runs what you ask, and you watch it happen live on screen. It works from anywhere, not only on the same Wi-Fi.

```
┌──────────────┐   WSS (chat/control)   ┌──────────────────┐   WSS   ┌──────────────────┐
│  Mobile app  │ ─────────────────────► │   App backend    │ ◄────── │  Desktop agent   │
│  (Flutter)   │ ◄───────────────────── │   (Go)           │ ──────► │  (Python)        │
│              │                        │ auth · pairing · │         │ LiteLLM · tools  │
│  live screen │ ◄──── WebRTC video ─── │ hub · LK tokens  │         │ approvals · mss  │
└──────────────┘         via LiveKit (SFU + TURN)          └─────────┴──────────────────┘
```

| Folder | What it is | Stack |
|---|---|---|
| `mobile/` | Phone app: login, pair laptop, chat, live screen, approvals | Flutter, livekit_client |
| `backend/` | App backend: auth, device pairing, WebSocket message hub, LiveKit token minting | Go, SQLite |
| `desktop/` | Desktop agent (daemon): LLM tool loop, shell/file/app tools, screen publisher | Python, LiteLLM, livekit, mss |
| `protocol/` | Message contract shared by all three (JSON Schema) | JSON Schema |
| `infra/` | docker-compose for backend + self-hosted LiveKit | Docker |
| `docs/` | Architecture, protocol, security, roadmap | Markdown |

## Quick start (local dev)

```bash
# 1. Backend
cp .env.example .env            # set DP_ADMIN_PASSWORD, DP_JWT_SECRET, LiveKit keys
make backend-run                # :8080

# 2. Desktop agent (on your Mac)
cd desktop && python -m venv .venv && source .venv/bin/activate
pip install -e .
lapwing setup                 # pick free LLM provider(s), store keys in Keychain
# in the mobile app: Devices → "Pair new laptop" → shows a 6-digit code
lapwing pair --server http://localhost:8080 --code 123456
lapwing run

# 3. Mobile app
cd mobile && flutter pub get && flutter run --dart-define=API_BASE=http://<your-ip>:8080

# 4. Browser client (http://localhost:5180/app; pair it from the panel: Devices → Pair a browser…)
make web-dev
```

Read in this order: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/PROTOCOL.md](docs/PROTOCOL.md), [docs/SECURITY.md](docs/SECURITY.md), [docs/ROADMAP.md](docs/ROADMAP.md).

## Contributing and license

Changes to `main` go through a reviewed pull request: see [CONTRIBUTING.md](CONTRIBUTING.md). Report security
problems privately, as described in [the security policy](.github/SECURITY.md).

Lapwing is licensed under the [GNU AGPL v3.0](LICENSE).
