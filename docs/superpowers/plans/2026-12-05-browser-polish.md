# Browser polish: implementation plan

Spec: [2026-12-05-browser-polish-design.md](../specs/2026-12-05-browser-polish-design.md). Code: `web/src`.
Each step ends with `npm test`, `npx tsc -b`, `npx oxlint src e2e`, `npm run build`, a check in the Browser pane
(local copy against the live server, `LAPWING_SERVER=https://lapwing.club`), and a commit.

## Step 1: shell and settings
- `icons.tsx`: inline SVG icons (stroke, currentColor, 16 px) with an accessible label: computer, settings,
  back, more, cursor (control), sound, sound off, chat, enter/exit full screen, zoom fit/actual, mic, plus,
  power (wake), lock, keyboard, clipboard, close, check.
- `prefs.ts`: theme (system / light / dark) and notifications (on/off) in localStorage, with subscribe; sets
  `data-theme` on `<html>`.
- `store.ts`: `saveThumb(deviceId, Blob)` / `thumb(deviceId)` (IndexedDB key `thumb:<id>`); forgetting a
  computer deletes its thumb too.
- `computers.ts`: one shared store for the computer list (devices + paired ids + thumbs), refreshed every
  15 s and on focus; `rename(id, name)`, `forget(id)`.
- `Shell.tsx`: sidebar (brand, computers, Settings) + main area. Wide (> 1024 px): both; narrow: the list is
  the start page and a computer or Settings fills the screen with a back button. Sidebar collapse toggle.
- `ComputerList.tsx`: rows with thumb, name, OS, status dot; ⋯ menu Rename / Forget on this browser;
  greyed rows for unpaired computers with how to pair; "Pair with a computer" (link, paste, camera) moves here.
- `Settings.tsx`: this browser (name, client id), paired computers, theme, notifications, sign out, sign out
  and forget.
- `App.tsx`: routes `/` `/c/<id>` `/settings` `/pair` inside the shell (pair and sign-in stay full page).
- `Session.tsx`: fills the main area instead of the whole window; saves a thumb (JPEG ~320 px, from the
  video element) when leaving a live session.
- `styles.css`: rewritten on panel tokens (light and dark), session included.
- Tests: `computers.test.ts` (list merge: paired/unpaired, sort online first), `prefs.test.ts`.

## Step 2: toolbar, connection dot, zoom
- `quality.ts`: `connection(stats) → 'good' | 'fair' | 'poor'` with the spec's thresholds; `screen.ts` exposes
  fps, kbps, rtt, last-frame time.
- Toolbar with icons + tooltips; zoom toggle (Fit / Actual size): the stage scrolls, the video gets its natural
  size; `toFrame` uses the element's box, so it already works — test it with a scrolled box.
- ⋯ menu grouped (Clipboard, Keyboard, Computer, Permissions, connection details).
- Tests: `quality.test.ts`, zoom mapping in `input.test.ts`.

## Step 3: wake, lock, lock screen
- `socket.ts`: `sendPlain('wake')` (the unencrypted envelope, as the phone).
- `chatState.ts`: `system.status` → toast (locked / screen on); `device.status` asleep/wake_at in the session.
- Session: Wake button and "Waking…" for asleep/offline; Lock and Wake display in ⋯; banner when
  `input_state.locked`; Take control off while locked. `screen.ts` passes `locked` through.
- Tests: chatState for `system.status`; wake envelope shape.

## Step 4: notifications
- `notify.ts`: `shouldNotify({hidden, focused, enabled, permission})`, `notify(title, body)` with click →
  `window.focus()`; title ● while an approval waits; ask permission from the approval dialog or Settings.
- Hooks in Session: approval.request, task done after busy.
- Tests: `notify.test.ts`.

## Step 5: installable app
- `public/manifest.webmanifest`, icons (192, 512, maskable) from `desktop/deskpilot_agent/assets/lapwing.png`,
  `public/sw.js` (network only, offline page for navigations), registration in `main.tsx`.
- Settings: Install button on `beforeinstallprompt`.
- Server: `.webmanifest` content type; `Service-Worker-Allowed` not needed (scope `/app/`).
- Test (Go): the manifest is served with `application/manifest+json`.

## Step 6: voice
- `public/recorder-worklet.js` (AudioWorklet: collects mono float frames) + `voice.ts`: downsample to
  16 kHz, `encodeWav(samples, 16000) → Uint8Array`, 55 s cap, then `voice.transcribe`; `chatState` resolves
  `voice.text` by id.
- Chat: mic button (hold, or click start/stop), recording timer, text into the box.
- Server: `Permissions-Policy` `microphone=(self)`.
- Tests: `voice.test.ts` (WAV header, downsampling, cap); Go header test.

## Step 7: polish everywhere
- Skeletons for the list; blurred last picture while connecting; offline / reconnecting / paused / unpaired
  states with what to do; `ErrorBoundary.tsx`; `?` shortcuts overlay; tablet breakpoints; focus outlines;
  accessible names.
- E2E: sign in, shell and settings render (extend `e2e/pairing.test.ts`).
- Deploy (with the user's OK) and check on the Mac and the ASUS.
