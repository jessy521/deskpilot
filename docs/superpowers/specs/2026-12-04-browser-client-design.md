# Browser client: control a computer from any web browser

Status: approved design, 2026-12-04. Built in five steps (see the end); each step is usable on its own.

## Problem

Lapwing reaches a computer only from the phone app. The user wants desktop-to-desktop control with
nothing installed on the viewing side, the way Zoom or TeamViewer quick support works in a browser. Two
kinds of people use it:

- **the owner**, from another computer, reaching their own paired computers (like the phone app);
- **someone they invite** for a one-off session (a friend or colleague with no Lapwing account).

## Decisions

| Question | Decision |
|---|---|
| Who uses it | Both the owner and invited people |
| Pairing the owner's browser | Two ways: at the computer (pairing link or QR), or by scanning the browser's QR with the phone |
| Browser paired by a phone | Gets the phone's own rules, never more; loosening still only at the computer |
| What a guest may do | Watch the screen; take control only of the apps picked when inviting; no agent, files, clipboard or folders |
| Where invites are made | Only at the computer (panel or menu bar) |
| How it's built | A new React + TypeScript web app in `web/`, served by the Lapwing server at `/app` |

Rejected: compiling the Flutter phone app for the web (a 2–3 MB download, weak keyboard handling for
remote control, key storage needs reworking anyway), and serving the page from the controlled computer
(the page's code would come from the machine being controlled, and NAT still needs the relay).

## Architecture

- `web/`: Vite, React and TypeScript, like `website/`. The Go server serves its build (`web/dist`) at
  `/app`, the same origin as the API and WebSockets.
- To the computer a browser is one more paired client with its own X25519 key, its own pair key and its
  own permission rules (`policy.py`), exactly like a phone. Same messages (`chat.user`, `stream.start`,
  take-over `ctl`/`move`/`click`/`key`/`text`…), same live screen and sound over LiveKit with the
  per-session video key.
- The computer stores a `kind` per paired client: `phone`, `browser` or `guest`.
- The server still relays only ciphertext and never holds a key.

### Keys in the browser

- WebCrypto X25519, AES-256-GCM and HKDF-SHA256. The private key is created non-extractable and kept
  in IndexedDB: page script can use it but not read it out.
- Needs current Chrome, Edge or Firefox, or Safari 17+. Older browsers see "Please update your browser".
- The TypeScript code must reproduce the shared test vectors (`desktop/tests/test_e2ee.py`,
  `mobile/test/e2ee_test.dart`).

## 1. Pairing the owner's browser at the computer

1. Panel → Devices → **Pair a browser…**. The owner picks its access first (a preset or their own rules).
2. The panel shows a QR code and a link `https://<server>/app/pair#<offer>`. The fragment carries the
   same one-time offer as the phone's QR today (offer id, claim token, 16-byte secret, the computer's
   public key). A fragment is never sent to the server.
3. On the other computer: open the link (sent to yourself by AirDrop, Messages or email) or press
   **Scan with camera** on `/app` and show the QR to the webcam. Sign in to the Lapwing account, and the
   browser claims the offer exactly as a phone does (`POST /api/pairing/claim`).

This reuses the existing pairing protocol unchanged.

## 2. Pairing the owner's browser with the phone

1. On the other computer: `/app`, sign in, **Add this browser**. The browser makes its key and shows a
   QR with its public key, a fresh 16-byte secret and a name ("Chrome on Windows").
2. Phone: ⋮ → **Add a browser**, scan it.
3. The phone sends `{browser pub, secret, name}` to the computer over the phone's own encrypted
   channel, so the server cannot swap keys. The computer derives the pair key from
   X25519(computer, browser) and the secret (same derivation as phone pairing), and sends the browser
   its public key and a MAC over the transcript through the server; the browser checks the MAC with the
   secret.
4. The browser's rules are a copy of the phone's at that moment (`kind: browser`, added by that phone).
   It never gets more; loosening later needs the computer, like every loosening. A paused phone can't add
   a browser.
5. The computer notifies: "Your phone added a browser: Chrome on Windows".

## 3. Invites (guests, no account)

1. At the computer only (panel or menu bar): **Invite someone…**
   - Take control: off, or on for picked apps (the app picker from Permissions).
   - Length: 30 minutes, 1 hour or 4 hours.
2. The computer makes an invite: an id, a 16-byte secret, and a guest token = HKDF(secret, "guest
   token"). It registers id, hash of the token and expiry with the server, and shows the link
   `https://<server>/app/join/<id>#<secret>.<computer public key>` to copy.
3. The guest opens it, types a name and waits. The browser makes a key, derives the pair key as in
   pairing (X25519 + secret), and joins over `/ws/guest` with the guest token.
4. **The computer asks: "Ankit wants to see your screen. Let in / Deny."** (menu bar notification and
   panel on Mac; tray and a small window on Windows). Nothing reaches the guest before Let in.
5. While a guest is in, an always-on-top bar shows "Ankit is watching · Stop" and the menu bar / tray
   icon turns red.
6. Guest rules (enforced on the computer by `policy.py`): every app `view` except Lapwing (always
   hidden), the picked apps `write` if control was allowed, no folders. Every message except the screen
   and take-over is refused (`chat.user`, file transfer, clipboard, wake…).
7. Stop, Deny or the time limit ends it: the computer deletes the guest's key and rules and the invite
   (`DELETE /api/invites/{id}`); the server also refuses an expired invite. A link works for one guest
   only.

## 4. The web app

**Owner**
- Sign in → **Computers**: paired computers with online / asleep / offline, and Wake.
- **Session**: the live screen fills the window; a collapsible chat panel on the right (agent chat,
  approvals, file transfer). Top bar: Take control (also Ctrl+Alt+Shift+C), Sound, Clipboard (send /
  get), Send file, Full screen, and ⋯ (Permissions read-only, Ctrl+Alt+Del for Windows, quality).

**Guest**
- "Waiting for Jess to let you in…", then the screen alone with a small top bar (Sound, Full screen,
  Leave) and a countdown to the end of the invite.

**Take-over input**
- Mouse: moves throttled to 60 per second (sending fewer movement messages keeps it smooth); clicks,
  double-clicks, right-clicks, drags, wheel and trackpad scrolling. Coordinates are relative to the
  video frame, so letterboxing and resizing don't shift them.
- Keyboard: captured while the screen has focus. Printable text → `text`; special keys and shortcuts →
  `key` with modifiers.
- Mac ⇄ Windows: by default Ctrl-shortcuts become ⌘ on a Mac and ⌘ becomes Ctrl on Windows; ⋯ has
  "Send keys exactly as pressed".
- Keys the browser would take (⌘Tab, ⌘W, Alt+Tab): in full screen, Chrome and Edge's Keyboard Lock
  passes them through; other browsers get toolbar buttons.
- The two clipboards stay separate; copying across happens only through the Clipboard buttons, with the
  phone's limits (no copied passwords for restricted clients, paste only into apps used fully).

## 5. Changes outside the web app

**Server (Go)**
- Serve `web/dist` at `/app` with a strict Content-Security-Policy (no third-party scripts),
  `frame-ancestors 'none'` and `Referrer-Policy: no-referrer`.
- Browsers sign in and connect like phones (`/ws/phone`, `/api/livekit/token`); the kind travels inside
  the encrypted pairing message.
- Invites: table `invites(id, device_id, token_hash, expires_at, used)`; `POST /api/invites` and
  `DELETE /api/invites/{id}` (device token); `GET /ws/guest` and `POST /api/guest/livekit/token`
  (guest token; refused once expired or used by another guest); rate limits on joining.

**Agent (Mac and Windows)**
- `kind` per paired client; the phone's "introduce a browser" message (rules copied from that phone).
- Guests: the guest rule set, Let in / Deny, the watching bar, cleanup at the end, refusing every message
  except the screen and take-over.

**Panel**
- Phones page becomes **Devices**: phones and browsers (with kind), **Pair a browser…**, **Invite
  someone…**, and active guests with Stop. Permissions lists browsers too.

**Phone app**
- ⋮ → **Add a browser** (scanner); the browsers it added are shown.

## Security

- The pairing and invite secrets never pass the server (QR, link fragment, or the phone's encrypted
  channel), so the server can't place itself between the browser and the computer.
- Admission at the computer means a leaked invite link alone gets nobody in.
- **Known limit**: as with any end-to-end encrypted web app, the browser runs whatever JavaScript the
  server sends. A compromised server could serve a page that misuses that browser's key; the damage is
  bounded by that browser's rules (never more than its pairing allowed; guests are narrow). The phone app
  doesn't share this. SECURITY.md will say so.

## Testing

- TypeScript (Vitest): the shared e2ee test vectors; key mapping; coordinate mapping.
- Go: invites, expiry, one guest per invite, rate limits.
- Python: guest rules, admission, a phone introducing a browser and the cap at the phone's rules.
- Playwright: real Chrome against a local server and a test agent — pairing, screen, take-over, an invite
  let in, used and expired.
- Real devices: the MacBook from Chrome and Safari on the ASUS; the ASUS from Safari on the Mac.

## Build order

1. **Web app basics**: sign in, computers list, pairing at the computer, live screen with sound,
   take-over with mouse and keyboard, shortcut mapping.
2. **Chat and the rest**: agent chat, approvals, file transfer, clipboard, permissions view.
3. **Pair with the phone**: "Add a browser" on the phone; rules capped at the phone's.
4. **Invites**: guest links, Let in / Deny, watching bar, time limits.
5. **Windows pass and docs**: Windows prompts and bars; SECURITY.md, PROTOCOL.md, ROADMAP.md.
