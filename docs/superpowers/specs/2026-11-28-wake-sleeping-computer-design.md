# Wake a sleeping computer from the phone

Status: approved approach (1 + 2), 2026-11-28. Mac first; Windows follows as phase 2.

## Problem

When the Mac sleeps (lid closed, on battery or charger) the phone shows "Offline" and cannot reach it.
AnyDesk solves this with Wake-on-LAN, which needs another device on the same network to send the
packet. The user is usually away from home and nothing else at home is left on, so Wake-on-LAN is out.

## What we found

- The Mac (MacBook Pro M2, `womp 1`, `tcpkeepalive 1`) keeps doing short **dark wakes** while asleep,
  even on battery with the lid closed: about 45 s awake, every 1–2 minutes at first
  (`pmset -g log`: "DarkWake … wifibt"). Later the gaps grow to roughly 15–30 minutes, and after about
  3 hours on battery the Mac enters standby, which stops them.
- The agent already runs during dark wakes. On 2026-11-27 between 21:00 and 21:05, with the lid
  closed, `agent.log` shows it reconnecting to the server within about 3 s of each dark wake.
- `system.wake_display()` (`caffeinate -u`) declares user activity, which turns a dark wake into a full
  wake.
- "Keep Mac awake" (`caffeinate -i`, on by default) already stops idle sleep. That leaves lid-close
  sleep as the real case to solve.

## Design

### 1. Wake request collected during dark wakes

**Agent: knowing it is asleep**
- The menu-bar app (`desktop/macos/main.swift`) observes `NSWorkspace.willSleepNotification` and
  `didWakeNotification`, and signals the agent process: `SIGUSR1` = going to sleep, `SIGUSR2` = fully
  awake. A dark wake fires no notification, so the "asleep" flag stays set through dark wakes.
- On `SIGUSR1`, the agent sends a content-free `presence` envelope `{"state": "asleep"}` to the hub.
- Whenever it connects while the flag is set (that is, during a dark wake), it sends the same envelope
  first.
- On `SIGUSR2`, it sends `{"state": "awake"}`.

**Agent: noticing the wake quickly**
- A 1 s ticker compares wall-clock time with monotonic time. A jump means the Mac was asleep, so the
  agent closes the socket and reconnects at once.
- This avoids waiting about 8 s for the dead connection to time out, which matters with a 45 s
  window.

**Hub (`backend/internal/hub`)**
- Desktops may now send `presence` and phones may send `wake`. Both are plaintext and carry no
  content, so end-to-end encryption is unaffected.
- Per device, the hub keeps `asleepSince` and `wakeRequestedAt`, in memory.
- `device.status` gains `asleep: bool` and `since: unix-ms`. It is broadcast on `presence` and on
  connect and disconnect.
- A desktop that is connected but asleep (in a dark wake) still counts as asleep for phones, so the
  phone doesn't flicker to "Online" every minute.
- `wake` from a phone:
  - If the desktop is connected (awake, or in a dark wake right now), forward it immediately.
  - Otherwise store it, ack the phone with `wake.pending`, and deliver it when the desktop next
    registers.
  - A stored request expires after 30 minutes.
- `GET /api/devices` adds `asleep` and `since`.

**Agent: on `wake`**
- Run `wake_display()`; this full-wakes the Mac, which fires `didWake` and clears the flag.
- Reply with `presence {"state": "awake"}`.
- Waking never unlocks anything; the existing unlock flow is unchanged.

**Phone**
- The device list and the chat screen show three states: **Online**, **Asleep · since 12:56** (with a
  **Wake** button), and **Offline** (no sleep notice was received: shut down, no internet, or the app
  quit).
- After the user presses Wake, the phone shows "Waking… your Mac checks in every minute or two; after
  a long sleep it can take up to 30 minutes". (No Cancel: a request simply runs out after 30 minutes.)
- When the Mac comes online, the phone connects as usual.
- If the request expires, the phone says the Mac didn't wake, probably because it is in deep sleep,
  and that opening the lid or plugging it in fixes it.

### 2. "Stay reachable while charging" (opt-in)

- A new menu item in the Mac app keeps the Mac fully awake, **including with the lid closed**, but
  only while it is on the charger.
- Turning it on asks for the admin password once. That installs
  `/etc/sudoers.d/lapwing-pmset`, which allows exactly `pmset -a disablesleep 0` and `pmset -a
  disablesleep 1` without a password.
- The app watches the power source (IOKit power-source notifications) and sets `disablesleep 1` on
  the charger and `0` on battery.
- `disablesleep` is set to `0` again when the app quits, when the option is turned off, and at every
  app start before the power source is checked. That way a crash can't leave a closed Mac awake in a
  bag on battery.
- Turning the option off removes the sudoers file (admin password again).

## Out of scope / limits

- A Mac that is shut down, has no internet, or is in standby after a long battery sleep can't be
  woken; the phone says so.
- Waking by a packet on the kept-alive connection (an instant wake with no dark-wake wait) is not
  relied on. If it happens, the hub's "forward immediately" path makes it instant for free.

## Phase 2: Windows

- The tray app reports `PBT_APMSUSPEND` / `PBT_APMRESUMEAUTOMATIC` the same way.
- Modern Standby laptops keep the network up while asleep. The equivalent of a dark wake, and whether
  the agent or the SYSTEM unlock service can check in during it, will be measured on the ASUS before
  building.
- The equivalent of "stay reachable while charging" is the lid action set to "do nothing" on AC
  (`powercfg`), which the SYSTEM service can set.

## Testing

- **Hub:** unit tests covering:
  - presence → status broadcast
  - wake forwarded to a connected desktop
  - wake stored, then delivered on register
  - wake expiry
  - an asleep desktop that connects during a dark wake still reads as asleep
- **Agent:** tests covering:
  - presence sent on the signal and on reconnect while asleep
  - the clock-jump detector forcing a reconnect
  - `wake` calling `wake_display` and replying "awake"
- **Phone:** widget/controller tests for the three states, plus the Wake → Waking → Online path and
  expiry.
- **Real check with the user:** lid closed on battery for 5 minutes, press Wake on the phone from
  mobile data, and time until the live screen works.
