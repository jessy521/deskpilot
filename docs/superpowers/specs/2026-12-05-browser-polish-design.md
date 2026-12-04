# Browser client: polish (Phase A)

Status: approved design, 2026-12-05. Follows [the browser client design](2026-12-04-browser-client-design.md)
(steps 1 and 2 are live at https://lapwing.club/app).

## Problem

The browser client works (screen, sound, take-over, chat, approvals, files, clipboard, permissions view) but
looks and feels like a prototype next to the phone app: a bare list of computers, text buttons, no way to wake
or lock a computer, no notice when the agent waits for you in a background tab, not installable, no voice, and
rough loading and error states.

## Decisions

| Question | Decision |
|---|---|
| Scope | All seven items below, in one round, built and deployable in order |
| Look | Match the Mac panel (desktop/panel): sidebar, grouped rows, system font, light and dark following the OS |
| Approval alerts | While the tab is open only (Notification API); no Web Push, no server change |
| Unlocking Windows | Phone only, as now; the browser shows the lock screen and says to unlock from the phone |
| UI technology | React with our own CSS and a small inline icon set; no UI kit (keeps the panel look, the size and the strict CSP) |

Not changed: the protocol and the computer's agent. The server changes one header (microphone, see §6) and
serves the manifest with its type.

## 1. App shell

- **Sidebar** (wide windows): the paired computers, each with a status dot (online / asleep / offline) and
  the last picture *this browser* saw of it (a small JPEG kept in IndexedDB when a session ends; never sent
  anywhere), then **Settings**. The selected computer opens in the main area; the sidebar can collapse.
- **Narrow windows and phones:** the sidebar is the start page; a computer opens full screen with a back
  button.
- **Per computer (⋯):** *Rename* (`PATCH /api/devices/{id}`), *Forget on this browser* (deletes this
  browser's keys for it, after a confirm). Removing a computer from the account stays in the phone and the
  panel (it unpairs every device).
- Computers on the account that this browser isn't paired with are listed greyed, with how to pair.
- **Settings** (`/app/settings`): this browser's name and client id, the computers it's paired with,
  notifications on/off, theme (system / light / dark), *Sign out*, *Sign out and forget this browser*.

## 2. Session toolbar

- Icon buttons with tooltips and accessible names: back, Take control, Sound, Chat, Zoom, Full screen, ⋯.
- **Connection dot:** green / amber / red from frames per second, bitrate and round-trip time
  (`getStats`), details on hover. Thresholds: red if no frame for 3 s or RTT > 400 ms; amber if RTT > 150 ms
  or fps < 5 while the screen changes; else green.
- **Zoom:** *Fit* (object-fit contain, as now) or *Actual size* (1 video pixel = 1 CSS pixel, scrolling).
  Pointer coordinates are computed from the video element's box in both modes (`toFrame` gets the scrolled,
  unscaled box).
- **⋯ menu, grouped:** Clipboard (paste / copy / get), Keyboard (shortcut buttons, exact keys), Computer
  (Wake display, Lock), Permissions…, connection details.

## 3. Wake, lock, lock screen

- **Asleep or offline computer:** a **Wake** button sends the unencrypted `wake` envelope the phone sends
  (the server queues it for the computer's next dark wake); the page shows "Waking…" until `device.status`
  says online, and the phone's wording if it doesn't wake (`device_offline`).
- **Lock** and **Wake display**: `system.lock`, `system.wake`; the result (`system.status`) shows as a toast.
- **Windows lock screen** (`input_state.locked`): a banner "This PC is locked. Unlock it from your phone
  (Lapwing app → ⋯ → Unlock)." Take control is off while locked. No unlock key in the browser.

## 4. Notifications (while the tab is open)

- When `approval.request` arrives and `document.hidden` or the window isn't focused: a system notification
  "Lapwing: the agent wants to run_shell on vivobook". Clicking it focuses the tab; the approval dialog is
  already open there.
- When the agent finishes a task (`chat.agent.done` after a busy state) while the tab is hidden: "Lapwing:
  done on vivobook" with the first line of the answer.
- The tab title gets a ● while an approval waits.
- Permission is asked the first time it's useful (the first approval while visible offers "Notify me when the
  tab is in the background"), or from Settings; never on page load. Off in Settings means never.
- Content stays end-to-end encrypted: the notification is made in the page from the decrypted message.

## 5. Installable app

- `manifest.webmanifest` (name Lapwing, `start_url` `/app/`, `scope` `/app/`, `display` standalone, theme
  colours, icons 192/512 and maskable) and the Lapwing icon in the sizes needed.
- A small service worker (`/app/sw.js`, scope `/app/`) that never caches the app's code: network only, and
  an inline offline page when the network fails for a navigation. The page always runs the deployed version.
- Chrome and Edge then offer **Install Lapwing**; Safari uses File → Add to Dock. Settings shows an Install
  button when the browser offers it (`beforeinstallprompt`).
- CSP stays as is (`worker-src 'self'` already allows it); the server serves `.webmanifest` with its type.

## 6. Voice

- A mic button in the chat box: hold to talk, or click to start and click to stop; 55 s at most.
- Recording: `getUserMedia` audio → an AudioWorklet that downsamples to 16 kHz mono → a WAV file in the page
  (~1.8 MB per 55 s, under the computer's 2 MB limit and the server's 4 MB message limit). WAV because both
  of the computer's transcribers accept it (Whisper and Gemini; Gemini doesn't take WebM).
- Sent as the existing `voice.transcribe {id, audio, mime: 'audio/wav'}`; the reply `voice.text` goes into
  the message box to edit and send, as on the phone. The microphone is released as soon as recording stops.
- `Permissions-Policy` on `/app` changes from `microphone=()` to `microphone=(self)` (one line in
  `backend/internal/httpapi/webapp.go`).

## 7. Polish everywhere

- Skeleton rows while the computer list loads; the session shows the last picture blurred while connecting.
- Clear states: offline (`navigator.onLine`), reconnecting (socket and LiveKit), computer offline, paused by
  its rules, not paired; each with what to do.
- An error boundary: "Something went wrong" with Reload, instead of a blank page.
- **?** opens a keyboard-shortcuts overlay (take control, full screen, zoom, chat, mute).
- The session page follows light/dark too (the screen area stays black). Tablet layout (sidebar collapses at
  ≤ 1024 px, chat overlays at ≤ 820 px). Visible focus outlines; every icon button has an accessible name.

## Testing

- Unit (Vitest): pointer mapping in Actual size, connection-dot thresholds, when to notify (hidden / focused /
  setting off), WAV encoding (header, sample rate, length cap), last-picture storage key and size.
- End to end: the existing test plus signing in and opening the shell and settings.
- Real: the Browser pane against the Mac, and Edge on the ASUS (install, notifications, voice, wake/lock).

## Build order

1. Shell and settings
2. Session toolbar, connection dot and zoom
3. Wake, lock and the lock-screen banner
4. Notifications
5. Installable app
6. Voice
7. Polish everywhere

Each step is committed with its tests and can be deployed on its own.
