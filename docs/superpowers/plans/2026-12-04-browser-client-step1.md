# Browser client, step 1: implementation plan

Spec: [2026-12-04-browser-client-design.md](../specs/2026-12-04-browser-client-design.md). This plan covers
**step 1 only**: sign in, the computer list, pairing a browser at the computer, the live screen with sound,
and take-over with mouse, keyboard and shortcut mapping. Chat, approvals, files, clipboard and the
permissions view are step 2; phone-introduced browsers are step 3; invites are step 4.

**Done when:** from Chrome or Safari on another computer you open `https://deskpilot.duckdns.org/app`,
sign in, pair with the link the Mac panel shows, open the Mac, see and hear it, and control it with mouse
and keyboard (⌘/Ctrl shortcuts mapped), with the browser's permission rules enforced on the Mac exactly as
for a phone.

## What the code tells us (constraints)

- **Pairing today replaces the old phone.** `pair._finish` (`desktop/deskpilot_agent/pair.py`) keeps one
  phone per computer. A browser must be added *next to* phones, and pairing a new phone must keep browsers.
- The claim (`POST /api/pairing/claim`) is MACed but not encrypted, so the browser's *kind* isn't sent by
  the browser: the computer knows it because it made a **browser offer**. The rules chosen in the panel are
  applied when that offer is claimed.
- The phone's crypto is `mobile/lib/core/e2ee.dart` (mirror of `e2ee.py`): X25519, HKDF-SHA256,
  AES-256-GCM `nonce‖ct‖tag`, client id = first 16 chars of base64url(SHA-256(pub)), message keys
  `msg p2d|d2p`, `input p2d|d2p`, AAD `"<device>|<client>|<dir>"`, `_id`/`_ts` inside, 300 s skew, replay
  cache. Vectors: `desktop/tests/test_e2ee.py` (`test_pairing_vectors_and_both_sides_agree`,
  `test_channel_vectors`) and `mobile/test/e2ee_test.dart`.
- Control channel: `wss://…/ws/phone?device_id=&token=<JWT>`, envelopes `{v:1,type,id,ts,session_id,
  payload}`; content only in `e2ee.msg {from|to, c}`; `session.sync {after}` to catch up; `device.status`
  and `error` come from the server unencrypted.
- Screen: `stream.start` → the computer sends `stream.key {key}` → LiveKit room via
  `POST /api/livekit/token {device_id}` with E2EE shared key = that string (Python:
  `KeyProviderOptions(shared_key=media_key.encode())`). Input goes on the LiveKit data channel, topic
  `input`, `{f: clientId, c: sealJson(event,'p2d',input)}`; state comes back on topic `input_state`,
  `{to, c}` with `{on, allowed, trusted, w, h, locked, unlock}`.
- Input events understood by the computer (`stream/control.py`): `ctl, move, click{b,n}, down, up,
  scroll{dx,dy}, text{s}, key{k,mods}`. `KEYCODES` has letters, digits, punctuation, enter, tab, space,
  backspace, escape, delete, home/end, page up/down, arrows — **no F1–F12**.
- Server: WebSocket origin check is skipped when `DP_ALLOWED_ORIGINS="*"`; static pages use
  `pages.go` with a strict CSP. The VM runs the binary from `/opt/deskpilot` behind Caddy.

## Task 1 — Spike: a browser decrypts the Mac's stream (de-risk first)

The one thing that could sink the approach: LiveKit's JS E2EE must derive the same frame key from the
shared string as the Python and Flutter SDKs.

1. Throwaway page in the scratchpad (not committed): `livekit-client` with `ExternalE2EEKeyProvider`,
   `setKey(mediaKey)`, the E2EE worker, `Room({e2ee:{keyProvider, worker}})`.
2. Get a real token and media key by temporarily logging `stream.key` in the agent while the phone
   watches (or run Task 6's socket by hand), connect, and check that video frames render (not
   green/garbled) and audio plays.
3. If the keys don't match, compare `ratchetSalt`, `ratchetWindowSize` and the KDF between
   `livekit-client` and the Python `rtc.KeyProviderOptions` defaults and set them explicitly on both sides.

**Exit:** a screenshot of the Mac's screen decoded in Chrome and in Safari. Record the exact
`livekit-client` version and options in the plan's notes.

## Task 2 — Scaffold `web/`

- `web/` with Vite + React + TypeScript, like `website/` (same Vite/TS/oxlint versions); `vitest`;
  `livekit-client` pinned to the version from Task 1. No other runtime dependencies.
- `vite.config.ts`: `base: '/app/'`; dev server proxies `/api` and `/ws` to `http://localhost:8080`.
- `src/`: `main.tsx`, `App.tsx` (routes by `location.pathname`: `/app` → Computers, `/app/pair` → Pair,
  `/app/c/<deviceId>` → Session; plain `history.pushState`, no router library), `styles.css` with light and
  dark themes following the panel's look.
- Makefile: `web-dev` (`cd web && npm run dev`), `web-build`, `web-test`.

**Test:** `npm run build` and `npm test` pass; `npm run dev` shows a blank app shell.

## Task 3 — `web/src/e2ee.ts` (crypto, matching the vectors)

- WebCrypto only: `X25519` (`generateKey`, `deriveBits`), `HKDF`, `HMAC`, `AES-GCM`, `SHA-256`.
- Functions mirroring `e2ee.dart`: `hkdf`, `seal`, `unseal`, `b64u/b64ud`, `clientIdOf(pub)`,
  `transcript`, `claimMac`, `pairKey`, and `PairKeys` with `sealJson(obj, dir, {input})` /
  `openJson(box, dir, {input})` (skew and replay checks identical to Dart).
- `Identity`: one X25519 key pair per browser profile, generated **non-extractable**, stored as
  `CryptoKey` in IndexedDB (`lapwing` db, store `keys`); public key raw bytes kept alongside.
- `KeyStore`: per computer, the derived message/input keys stored as non-extractable AES-GCM `CryptoKey`s
  in IndexedDB (the raw pair key is never stored).
- Unsupported browser (no X25519 in WebCrypto) → `UnsupportedBrowser` error that the UI turns into
  "Please update your browser".

**Tests (`e2ee.test.ts`, run in Vitest with Node's WebCrypto):** every value in `test_pairing_vectors_and_
both_sides_agree` and `test_channel_vectors` (copy the constants, with a comment pointing at both
originals); seal/open round trip; tampered box, stale `_ts` and replayed `_id` are rejected. For the
vectors that need a fixed private key, import it as a test-only extractable key (`pkcs8`), since
production keys are generated non-extractable.

## Task 4 — `web/src/api.ts` and sign-in

- `login(email, password)`, `register` (only if the server allows sign-up), `devices()`,
  `claimPairing(offerId, token, {pub, name, mac})`, `liveKitToken(deviceId)`. Same JSON as `api_client.dart`.
- The JWT lives in `localStorage` (`lapwing.token`); a 401 signs out. Sign-out also offers "Forget this
  browser's keys" (clears IndexedDB).
- `SignIn` screen: email, password, errors from the server's `{error}`.

**Tests:** Vitest with a mocked `fetch` for request shapes and 401 handling.

## Task 5 — Agent: browser pairing next to phones

`desktop/deskpilot_agent/`:
- `e2ee.Phone` gains `kind: str = "phone"` (old keychain entries load as phones).
- `pair.pair(settings, on_qr, *, kind="phone", rules: Policy | None = None)`:
  - `kind="browser"`: the QR/link is `https://<server>/app/pair#v=1&o=&t=&x=&k=&n=` (same fields as the
    `lapwing://pair` link, in the fragment); pairing **adds** the browser and keeps every other client.
  - `kind="phone"`: as today, but replacing an old phone keeps browsers.
  - When `rules` is given, `policy.change(client_id, rules)` is applied right after the claim succeeds,
    before the client can connect (no confirmation needed: pairing is done at the computer, and Lapwing is
    always hidden from restricted clients, so nobody remote can click it).
- `panel_api.pair` accepts `{kind, preset}`; `policy_get` returns `kind` per client so the panel can label
  it.

`desktop/panel/`:
- Phones page → **Devices** (title and nav), rows show "iPhone · phone" / "Chrome · browser".
- **Pair a browser…**: step 1 choose access (the four presets, default Guest; "Set your own rules after
  pairing" note), step 2 the QR and the link with **Copy link**, a hint "Open it on the other computer, or
  scan the QR with its camera", waiting state, then "Chrome on Windows is paired".
- Permissions lists browsers like phones (labelled).

**Tests (`desktop/tests/`):** pairing a browser keeps the phone; pairing a phone keeps browsers;
`rules` applied at claim; the link format (fragment carries `x` and `k`; nothing secret in the query);
old `Phone` entries without `kind` load.

## Task 6 — `web/src/socket.ts` (control channel)

- `ControlSocket(deviceId, token, keys)`: connects `/ws/phone`, pings every 15 s, reconnects with
  backoff (1 s → 10 s), small outbox (50 messages, 30 s), reconnects on `visibilitychange` if a ping gets no
  answer in 5 s — the same behaviour as `control_socket.dart`.
- `send(type, payload)` seals into `e2ee.msg {from: clientId, c}`; incoming `e2ee.msg` is opened with
  `d2p`; `e2ee.reject` → "This computer no longer knows this browser" with a re-pair hint.
- On connect: `session.sync {after: lastSeq}`.

**Tests:** a fake WebSocket: sealing/opening, outbox flush, reconnect timing, `e2ee.reject` handling.

## Task 7 — Pair page (`/app/pair#…`)

- Parse the fragment (`v,o,t,x,k,n,u`), then `history.replaceState` to drop it from the address bar.
- Wrong server (`u` ≠ this origin) → clear error. Not signed in → sign in first, then continue.
- Claim: `claimMac` with this browser's identity, name = `"<Browser> on <OS>"` from `navigator.userAgentData`
  or the user agent; on success derive and store the keys, then go to the Computers page.
- **Scan with camera** on the Computers page: `BarcodeDetector` + `getUserMedia` where available
  (Chrome, Edge); elsewhere the button explains "Open the link instead". The scanned text must be a
  pairing link for this server.

**Tests:** fragment parsing (good, missing fields, wrong lengths); the URL is cleaned; claim request shape.

## Task 8 — Computers page

- Lists `devices()` with online / asleep / offline (and refreshes on `device.status`). Only computers this
  browser has keys for are openable; others show "Pair this browser with <name>" with the hint to use the
  panel's **Pair a browser…**.
- Wake button for asleep computers (sends `system.wake` — already allowed for any paired client).

## Task 9 — Server: serve `/app`

`backend/`:
- Config `DP_WEB_DIR` (empty → `/app` returns 404). `GET /app/` and `GET /app/{path...}` serve files from it;
  unknown paths fall back to `index.html` (client-side routes); hashed assets get
  `Cache-Control: public, max-age=31536000, immutable`, `index.html` gets `no-cache`.
- Headers on every `/app` response: `Content-Security-Policy: default-src 'self'; script-src 'self';
  worker-src 'self' blob:; connect-src 'self' <LiveKit URL as wss://…>; media-src 'self' blob:; img-src
  'self' data: blob:; style-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'`,
  `Referrer-Policy: no-referrer`, `X-Content-Type-Options: nosniff`, `Permissions-Policy: camera=(self),
  microphone=(), geolocation=()`.
- WebSocket origin: when `DP_ALLOWED_ORIGINS` is set, it must include the site itself; with `*`, keep
  accepting apps that send no `Origin`, but reject a browser `Origin` that isn't this server's (stops other
  websites from opening sockets with a stolen token).
- `infra/vm/setup.sh` and the deploy notes: copy `web/dist` to `/opt/deskpilot/web` and set `DP_WEB_DIR`.

**Tests (`api_test.go`):** files served, SPA fallback, cache headers, CSP present, `/app` 404 when unset,
WebSocket refused from a foreign `Origin`.

## Task 10 — Session page: screen and sound

- `/app/c/<deviceId>`: opens the `ControlSocket`, sends `stream.start`, waits for `stream.key`, gets a
  LiveKit token, joins with E2EE (options from Task 1). The video fills the window (`object-fit: contain`),
  on a black background.
- Sound: the screen-share audio track plays; a **Sound** toggle disables the track (stops the download),
  remembered in `localStorage`. Browsers block autoplay with sound: start muted with a "Click to turn on
  sound" chip if `play()` is refused.
- Leaving or hiding the tab for more than 60 s sends `stream.stop`; coming back restarts it.
- Reconnects like `screen_controller.dart`: "Reconnecting…" overlay; no video for 8 s → ask again.
- Speed readout (fps, kbps, ping) from `getStats`, toggled in ⋯.

## Task 11 — Take-over: mouse and keyboard (`web/src/input.ts` + `Session`)

Pure functions (unit-tested) plus the event wiring:
- `toFrame(clientX, clientY, videoRect, screenW, screenH)` → normalised `{x, y}` inside the letterboxed
  picture, or `null` in the black bars.
- Mouse: `move` throttled to one per animation frame (≤ 60/s), sent unreliable; `down/up` for left-button
  drags (a press that moves < 4 px and releases is a `click` instead); `click {b:'right'}` on context menu
  (default menu suppressed); `click {n:2}` for the second click of a double-click; `wheel` → `scroll`
  (pixel deltas; line deltas × 16), summed per frame.
- Keyboard (only while control is on and the video has focus):
  - printable characters without Ctrl/⌘/Alt → `text` (batched per frame);
  - everything else → `key {k, mods}` with names from `KeyboardEvent.code`/`key` mapped to the
    computer's names (`enter, tab, space, backspace, escape, delete, home, end, pageup, pagedown,
    left/right/up/down, f1…f12`, letters, digits, punctuation);
  - `preventDefault` so the browser doesn't act on them.
- Shortcut mapping: `mapMods(mods, viewerIsMac, targetIsMac, exact)` — viewer Windows/Linux → Mac:
  `ctrl` → `cmd`; viewer Mac → Windows: `cmd` → `ctrl`; "Send keys exactly as pressed" in ⋯ turns it off.
  Target OS from `devices()` (`os`).
- Full screen + Keyboard Lock (`navigator.keyboard.lock()` in Chrome/Edge) so ⌘Tab / Alt+Tab / ⌘W reach
  the computer; elsewhere the ⋯ menu has buttons for ⌘Tab/Alt+Tab, ⌘W/Ctrl+W, ⌘Q/Alt+F4, Ctrl+Alt+Del.
- **Take control** button and Ctrl+Alt+Shift+C toggle `ctl`; the computer's `input_state` drives the UI
  (refused because of rules → "This browser can't control this computer"; `trusted:false` → "Allow
  Lapwing under Accessibility on the Mac").

**Tests (`input.test.ts`):** letterbox maths at several aspect ratios; click vs drag threshold; wheel
summing; key mapping table; Mac⇄Windows modifier mapping in all four directions plus "exact".

## Task 12 — Agent: keys a keyboard needs

- `stream/control.py` `KEYCODES`: add `f1`–`f12` (macOS virtual key codes 122, 120, 99, 118, 96, 97, 98,
  100, 101, 109, 103, 111) and `forwarddelete` (117, the same as `delete`); check the Windows backend's
  table has the same names (VK_F1…VK_F12).
- Policy checks are unchanged: typing and clicks from a browser go through `policy.input_blocked` like a
  phone's.

**Tests:** F-keys reach the backend on both tables; a browser client's input is refused in a `view`
app (same test as phones, with a browser client id).

## Task 13 — End-to-end test

`web/e2e/` with Playwright (Chromium):
- Start the Go server on a temp DB with `DP_WEB_DIR=web/dist`.
- A **fake computer** in Node using `e2ee.ts`: creates a browser offer the way `pair.py` does, prints the
  link, waits for the claim, then answers `stream.start` with a `stream.key` and echoes input events back.
- The test opens the link, signs up, pairs, opens the computer, checks the encrypted round trip and that a
  click on the video arrives at the fake computer with the right normalised coordinates.
- Video decoding itself is covered by Task 1 and the manual checks.

## Task 14 — Docs, deploy and real-device check

- `docs/PROTOCOL.md`: client kinds and the browser pairing link; `docs/SECURITY.md`: the web app's trust
  limit (the server serves the JavaScript), what the CSP and origin checks guard; `docs/ARCHITECTURE.md`:
  the web client; `README.md`: `make web-dev`.
- Deploy: build `web/`, copy to the VM, set `DP_WEB_DIR`, restart.
- Manual check:
  - MacBook from Chrome and Safari on the ASUS: pair, see, hear, click, drag, scroll, type, ⌘C/⌘V
    from Windows (Ctrl+C mapped), full screen with Keyboard Lock in Chrome.
  - Restricted browser (Guest): Lapwing hidden, view-only apps refuse clicks, refusals count toward pausing.
  - A network drop (turn Wi-Fi off and on) recovers.

## Order and size

1 → 2 → 3 → (4, 5, 9 in any order) → 6 → 7 → 8 → 10 → 11 → 12 → 13 → 14.
About 2–3 days. Commit after each task (tests passing); push at the end of the step.
