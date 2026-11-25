# Lapwing on Windows (preview)

The laptop agent runs on Windows 10 and 11 (64-bit; Windows on ARM works too). Install it with
**LapwingSetup.exe**: it lives as an icon by the clock and starts when you sign in. Nothing else to install.

## What works

| Feature | Windows |
|---|---|
| Chat with the AI agent, approvals, voice input | Yes |
| QR pairing, end-to-end encryption | Yes |
| Live screen on the phone | Yes |
| Take control (tap, drag, scroll, type, shortcuts) | Yes: the phone's ⌘ acts as Ctrl |
| Open apps (Start menu) and websites (any browser) | Yes |
| PowerShell commands (read-only ones run without asking) | Yes |
| Lock, wake screen, laptop brightness | Yes |
| Unlock from the phone (you type your PIN in Take control) | Yes, once you turn it on (see below) |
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

### Unlocking from the phone

Windows draws the lock screen on a protected desktop that no normal app can see or type on, so out of the
box you lock the PC from the phone but unlock it at the PC (the live screen shows a dark placeholder while
it's locked). To unlock from the phone, turn it on once per PC:

1. On the PC: Lapwing icon → **Allow unlocking from my phone…**. Windows asks an administrator to confirm,
   then shows a QR code.
2. On the phone: open the PC → **⋯ → Unlock from phone** and scan it.

From then on, when the PC is locked the live screen shows the real lock screen, and Take control types on
it: tap to show the password box and type your PIN or password yourself. Lapwing never stores it.

How it's protected:

- It's a small Windows service (`LapwingUnlock`, about 20 KB), compiled on your PC from readable source
  (`deskpilot_agent/assets/LapwingUnlock.cs`) by the C# compiler built into Windows, and installed in
  `C:\Program Files\Lapwing`, where normal programs can't change it.
- Only **your phone** can type on the lock screen: it seals every tap and key with a key that only the
  service has (stored in `C:\ProgramData\Lapwing`, readable only by the system and administrators). The
  Lapwing agent just relays those messages: it can't read what you type (your PIN) or forge input, and
  neither can any other program running as you. Each message works once and only within a minute.
- It only acts on the lock screen, never on your normal desktop, and refuses while an administrator (UAC)
  prompt is showing.
- Turning it off (same menu item) removes the service and its key; uninstalling Lapwing does too.

After the PC restarts, sign in at the PC once: Lapwing only runs while you're signed in (locked is fine).

## Install

1. Run **LapwingSetup-<version>.exe**. It installs for your account only (no admin prompt) to
   `%LOCALAPPDATA%\Programs\Lapwing`. Leave **"Start Lapwing when I sign in"** ticked so your phone can
   always reach the PC.
   Windows may show "Windows protected your PC" because the installer isn't code-signed yet: choose
   **More info → Run anyway**.
2. The Lapwing icon appears by the clock (click **^** if it's hidden; drag it onto the taskbar to keep it
   visible). The first time, it opens what's missing:
   - **Set up AI keys** opens a window that asks for your free keys (Gemini, Groq…). Close it when done.
   - **Pair a phone** shows a QR code: in the Lapwing app tap **Pair laptop** and scan it.
3. Done: the icon turns green when it's connected.

The first time, Windows Firewall may ask about Lapwing: allow it on private networks.

### The tray menu

Right-click (or click) the icon:

| Item | What it does |
|---|---|
| Status, phone, "watching" lines | Connected / Reconnecting…, whether the phone app is open, and whether your phone is watching or controlling the screen |
| Pair a phone… / Disconnect *phone*… | Shows the pairing QR code, or forgets the paired phone |
| Set up AI keys… | Adds or changes your AI keys |
| Allow unlocking from my phone… | Turns unlocking from the phone on or off (see above) |
| Pause agent / Resume agent | Takes the PC offline for your phone without quitting |
| Open log / Open settings folder | `%USERPROFILE%\.deskpilot\agent.log` and that folder |
| Start at login | Starts Lapwing when you sign in |
| Quit Lapwing | Stops everything |

The icon's dot: **green** connected, **amber** connecting, **grey** paused or waiting for you, **blue** your
phone is watching or controlling the screen.

`lapwing-cli.exe` in the install folder is the same agent as a command line (`lapwing-cli status`,
`lapwing-cli check`…).

**Uninstall:** Settings → Apps → Lapwing → Uninstall. Your settings and pairing stay in
`%USERPROFILE%\.deskpilot` (keys in Credential Manager), so reinstalling keeps working with the same phone;
delete that folder to remove them too.

## Run from source (developers)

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
   In the Lapwing app tap **Pair laptop** and scan it. (From source the default server is a local backend,
   so name the public one once; it's saved.)

   ```powershell
   .venv\Scripts\lapwing pair --server https://deskpilot.duckdns.org
   ```

5. Start the agent and keep the window open, or run the tray app instead:

   ```powershell
   .venv\Scripts\lapwing run
   ```

   ```powershell
   .venv\Scripts\lapwing tray
   ```

The first time, Windows Firewall may ask about Python: allow it on private networks.

Settings and the log live in `%USERPROFILE%\.deskpilot\`; keys are stored in Windows Credential Manager.

## Updating

```powershell
cd lapwing
git pull
desktop\.venv\Scripts\pip install -e desktop
```

## Build the installer

On Windows (64-bit Python 3.12, so the app runs on any 64-bit PC), with
[Inno Setup 6](https://jrsoftware.org/isdl.php) installed:

```powershell
cd lapwing\desktop
py -3.12 -m venv .venv
.venv\Scripts\pip install -e . pyinstaller
powershell -ExecutionPolicy Bypass -File packaging\windows\build.ps1
```

It writes `packaging\windows\output\LapwingSetup-<version>.exe` (the version comes from `pyproject.toml`).
`dist\Lapwing\` holds the unpacked app: `Lapwing.exe` (tray) and `lapwing-cli.exe` (command line) share
one bundled Python, so users need nothing else. The installed app talks to `https://deskpilot.duckdns.org`
by default.
