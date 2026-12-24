# Roadmap

## Phase 0: Skeleton (week 1)
- [x] Backend: login, pairing, device list, WS hub (scaffold done)
- [x] Desktop: pair + connect + echo `chat.user` back
- [x] Mobile: login → pair → chat screen sending/receiving envelopes
- **Exit:** a phone message round-trips through the laptop over mobile data ✅ (2026-11-20, real iPhone)

## Phase 1: Agent (weeks 2–3)
- [x] LiteLLM router with Gemini → Groq → Ollama fallback; `lapwing setup` wizard
- [x] Tools: `run_shell`, `read_file`, `write_file`, `list_dir`, `open_app`, `open_url`, `screenshot`
- [x] Approval flow end to end; audit log
- [x] Streaming deltas + cancel
- **Exit:** "find the largest 5 files in Downloads and zip them" works from the phone ✅ (2026-11-20)

## Phase 2: Live screen (weeks 3–4)
- [x] LiveKit token endpoint; desktop publishes screen on `stream.start`
- [ ] Mobile split view: video top, chat bottom; pinch-zoom
- [ ] Adaptive fps (drop to 2 fps when idle)
- **Exit:** watch the agent work live from outside the home network

## Phase 3: Hardening (weeks 5–6)
- [x] macOS menu bar app (`desktop/macos`, Swift wrapper so permissions belong to Lapwing) + start at login
- [ ] Reconnect/backoff everywhere; offline queue
- [x] End-to-end encryption: chat, commands, approvals, live video and take-over input (safety code confirmed on the Mac)
- [ ] Biometric lock in app; device revoke
- [x] Deploy backend to a small VM (GCP e2-micro) with Caddy TLS (`infra/vm`, https://lapwing.club; the old https://deskpilot.duckdns.org still answers)

## Phase 4: Nice to have
- [x] Take-over mode: full-screen view, tap/drag/scroll/type on the stream → Quartz events on the Mac (over the LiveKit data channel)
- [x] Vision: the agent "looks" at the screen (`screen_look`, Gemini Flash vision) and clicks by position (`screen_click`)
- [x] MCP client: tools from the user's MCP servers (`lapwing mcp add`, see [MCP.md](MCP.md))
- [x] Voice input
- [x] File transfer phone ⇄ laptop; clipboard sync
- [x] Windows support (Linux not yet)
- [x] Wake a sleeping computer from the phone
- [x] Permission rules per paired device (folders, apps, pausing; loosening only at the computer)
- [x] Privacy curtain: the computer's own screen black and its keyboard/mouse blocked while used remotely
  (design: superpowers/specs/2026-12-08-privacy-curtain-design.md; Windows not yet tried on a real PC)
- [ ] Multi-user accounts → SaaS

## Phase 5: Browser client (design: superpowers/specs/2026-12-04-browser-client-design.md)
- [x] Step 1: sign in, pair a browser at the computer, live screen with sound, take-over with mouse and keyboard
  (live at https://deskpilot.duckdns.org/app since 2026-12-04; checked from Edge on Windows)
- [x] Step 2: chat, approvals, file transfer, clipboard, permissions view in the browser (live 2026-12-04)
- [x] Polish (design: superpowers/specs/2026-12-05-browser-polish-design.md): app shell, toolbar and zoom, wake/lock,
  background notifications, installable app, voice, error/offline states (live 2026-12-07)
- [x] iPhone in the browser instead of an App Store app: the phone app's layout, touch take-over (`touch.ts`, `TouchView.tsx`),
  on-screen keyboard, AI model picker; checked in the iOS Simulator's Safari with a simulated computer (2026-12-24)
- [ ] Step 3: pair a browser by scanning it with the phone (capped at the phone's rules)
- [ ] Step 4: invites for other people (Let in / Deny, watching bar, time limits)
- [ ] Step 5: Windows prompts and bars, docs
