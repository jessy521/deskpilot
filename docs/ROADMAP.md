# Roadmap

## Phase 0: Skeleton (week 1)
- [ ] Backend: login, pairing, device list, WS hub (scaffold done)
- [ ] Desktop: pair + connect + echo `chat.user` back
- [ ] Mobile: login → pair → chat screen sending/receiving envelopes
- **Exit:** a phone message round-trips through the laptop over mobile data

## Phase 1: Agent (weeks 2–3)
- [ ] LiteLLM router with Gemini → Groq → Ollama fallback; `deskpilot setup` wizard
- [ ] Tools: `run_shell`, `read_file`, `write_file`, `list_dir`, `open_app`, `open_url`, `screenshot`
- [ ] Approval flow end to end; audit log
- [ ] Streaming deltas + cancel
- **Exit:** "find the largest 5 files in Downloads and zip them" works from the phone

## Phase 2: Live screen (weeks 3–4)
- [ ] LiveKit token endpoint; desktop publishes screen on `stream.start`
- [ ] Mobile split view: video top, chat bottom; pinch-zoom
- [ ] Adaptive fps (drop to 2 fps when idle)
- **Exit:** watch the agent work live from outside the home network

## Phase 3: Hardening (weeks 5–6)
- [ ] macOS menubar app (rumps) + launchd autostart
- [ ] Reconnect/backoff everywhere; offline queue
- [ ] E2E encryption of control payloads
- [ ] Biometric lock in app; device revoke
- [ ] Deploy backend to a small VM (GCP e2-micro) with Caddy TLS

## Phase 4: Nice to have
- Take-over mode (tap/type on the stream → pyautogui on desktop)
- Vision: the agent "looks" at the screen (Gemini Flash vision) to drive GUI apps
- Voice input (on-device STT)
- File transfer phone ⇄ laptop
- Windows/Linux support
- Multi-user accounts → SaaS
