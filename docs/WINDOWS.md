# Lapwing on Windows (preview)

The laptop agent runs on Windows 10 and 11. For now you start it from a terminal; a tray icon and a
one-click installer come next.

## What works

| Feature | Windows |
|---|---|
| Chat with the AI agent, approvals, voice input | Yes |
| QR pairing, end-to-end encryption | Yes |
| Live screen on the phone | Yes |
| Take control (tap, drag, scroll, type, shortcuts) | Yes: the phone's ⌘ acts as Ctrl |
| Open apps (Start menu) and websites (any browser) | Yes |
| PowerShell commands (read-only ones run without asking) | Yes |
| Lock, wake screen, laptop brightness | Yes (unlock at the PC, see below) |
| Keeps the PC from idle-sleeping while running | Yes |
| Media: play, pause, next, previous, what's playing (Spotify, YouTube in a browser, Media Player…) | Yes |
| Volume and mute | Yes |
| Clicking and typing inside apps for you (buttons, fields, menus, web pages) | Yes, via UI Automation |

Windows doesn't let a normal app control windows running as administrator (UAC prompts, admin tools).
Neither the agent nor Take control can read or click those, by design.

**Working inside apps:** the agent reads a window's buttons and fields by name with Windows UI
Automation (what Narrator uses), then presses or types into them. The first action in each app asks you
once; buttons like Send, Delete, Buy or Pay always ask. It only types once the right window is in front:
if Windows won't bring it forward, nothing is typed and the agent offers Take control instead.

**Locking:** you can lock the PC from the phone, but you unlock it at the PC itself. Windows runs the
lock screen on a protected desktop that no normal app can see or type into. While it's locked, the live
screen shows a dark placeholder; the real screen comes back as soon as the PC is unlocked.

## Set up

1. Install **Python 3.12** from [python.org](https://www.python.org/downloads/windows/) and tick
   **"Add python.exe to PATH"** in the installer. Install **Git** from [git-scm.com](https://git-scm.com).
2. Open **PowerShell** and run:

   ```powershell
   git clone https://github.com/jessy521/deskpilot.git lapwing
   cd lapwing\desktop
   py -3.12 -m venv .venv
   .venv\Scripts\pip install -e .
   ```

3. Add the free AI keys (Gemini, Groq…), the same way as on the Mac:

   ```powershell
   .venv\Scripts\lapwing setup
   ```

4. Pair your phone: this shows a QR code in the terminal (use **Windows Terminal** for a crisp code).
   In the Lapwing app tap **Pair laptop** and scan it.

   ```powershell
   .venv\Scripts\lapwing pair --server https://deskpilot.duckdns.org
   ```

5. Start the agent and keep the window open:

   ```powershell
   .venv\Scripts\lapwing run
   ```

The first time, Windows Firewall may ask about Python: allow it on private networks.

Settings and the log live in `%USERPROFILE%\.deskpilot\`; keys are stored in Windows Credential Manager.

## Updating

```powershell
cd lapwing
git pull
desktop\.venv\Scripts\pip install -e desktop
```
