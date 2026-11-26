# Lapwing panel

A desktop window for everything on this computer's side of Lapwing:

- **Overview**: is the agent running and connected, main model, paired phones, last action
- **Models & keys**: add or replace API keys (saved in the system keychain, never shown again), choose the
  main model (the first one with a key; the rest are fallbacks), test a key, add Claude / Gemini / Groq / …
- **Phones**: paired phones, remove one, pair a new one with a QR code
- **Activity**: every action the agent took (the audit log) and the agent's log
- **MCP servers**: add, check and remove servers whose tools the agent can use
- **Settings**: steps per task, approval timeout, live-screen quality, take-over, private mode

Changes to models, keys, phones, MCP servers and settings apply after **Restart agent**.

## Run

```bash
cd desktop/panel
npm install      # also downloads the Electron app itself
npm start
```

It uses the agent's Python in `desktop/.venv` (set `LAPWING_PYTHON` to use another one) and talks to it
through `deskpilot_agent/panel_api.py`: one JSON command per call, so the panel never reads the keychain or
config files itself.
