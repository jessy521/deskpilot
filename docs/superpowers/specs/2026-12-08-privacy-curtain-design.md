# Privacy curtain

Status: approved 2026-12-08. Mac and Windows; phone and browser get the switch.

## Problem

While you (or the agent) work on the computer from the phone, anyone walking past the desk sees
everything on its monitor and can grab the keyboard or mouse.

## What it does

- A **Curtain** switch on the live screen (phone full-screen toolbar, browser toolbar). Only a client with
  full access may use it; guests and limited phones never see it.
- While it is on, the computer's monitor shows black with one line: "This computer is being used
  remotely with Lapwing." The phone still sees the real screen.
- The computer's own keyboard and mouse are blocked. Input from Lapwing (take-over, the agent) still
  works.
- It ends when:
  - the phone switches it off (no lock: that's the owner's choice);
  - the live screen ends for 10 s (the phone closed it, or its connection dropped and the stream's
    45 s grace ran out): **the computer locks first**, then the curtain lifts;
  - the agent stops or Lapwing quits: **lock first**, then lift;
  - someone at the desk **holds Esc for 3 seconds**: lock first, then lift, and the phone is told.
- Every on/off goes to the audit log.

## How

**What we measured (macOS 26, 2026-12-08):** a window with `NSWindow.sharingType = .none` is left out of
ScreenCaptureKit (the live screen), `screencapture` (the agent's vision) and CGWindowListCreateImage
(mss). So the curtain needs no change to capture on the Mac.

**Agent (`deskpilot_agent/curtain.py`)**
- `curtain.set {on}` from a client → checks: not a guest, full access, live screen running, and a
  curtain host available. Replies and broadcasts `curtain.state {on, reason?}`; `session.sync` also gets it.
- Mac host: the menu-bar app draws it. The agent logs `privacy curtain: on` / `off`, which the app reads
  (as it does for guests). The app starts the agent with `LAPWING_CURTAIN=1`; without it (agent run from
  a terminal) the curtain is unavailable. If the app dies, the agent sees its parent change and locks.
- Windows host: the agent draws it itself (`curtain_win.py`): a topmost click-through window with
  `SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)`, and low-level keyboard/mouse hooks that drop input
  not flagged as injected.
- A 1 s watch: Esc escape file from the Mac app (`~/.deskpilot/curtain.escape`), the live screen off
  for 10 s, the Mac app gone.

**Mac app (`desktop/macos/main.swift`)**
- One black, click-through, never-key panel per screen at shielding level, on every Space, with
  `sharingType = .none`.
- An active event tap at the HID level that drops keyboard and mouse events whose source process is 0
  (hardware). Esc held 3 s → lock (⌃⌘Q, fallback display sleep), lift, write the escape file.
- If the app hangs, macOS turns the tap off by itself, so the desk is never locked out for good.
- Agent exits or the app quits while the curtain is on → lock, lift.

**Phone / browser**: a Curtain button next to sound and clipboard; a "Curtain on" badge.

## Limits

- The login and lock screens are drawn above every app; they show nothing private.
- The power button, Touch ID and Force Quit (⌥⌘⎋) can't be blocked: they end in a lock.
- Windows: Ctrl+Alt+Del can't be blocked, and windows of elevated programs ignore our hooks; the agent
  locks the PC as soon as the secure desktop or Task Manager appears while the curtain is on.
- Sound still plays on the computer's speakers (muting them is a later step).
