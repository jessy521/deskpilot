# Security model

You're exposing remote shell plus screen access to a laptop, so treat this as critical from v0.

## Threats and mitigations

| Threat | Mitigation |
|---|---|
| Stolen phone session | Short-lived JWT (12 h); device list allows instant revoke; biometric unlock in app (v1) |
| Rogue desktop pairing | 6-digit code, 5-min TTL, single use, rate-limited; created only by an authenticated phone |
| Device token leak | Stored in macOS Keychain (via `keyring`); only a SHA-256 hash is stored server-side |
| Backend / LiveKit / cloud provider reading or injecting traffic | End-to-end encryption (below): chat, commands, approvals, live video and take-over input are encrypted between phone and Mac; once on, the Mac refuses unencrypted commands |
| Destructive agent actions | Each tool declares `risk`: `low` auto-runs, `medium`/`high` require phone approval; deny on timeout; command denylist (`rm -rf /`, `sudo`, `mkfs`, `dd`, …) |
| Prompt injection (from files/web pages the agent reads) | Tool output is wrapped as untrusted data in the prompt; risky tools always need approval regardless of what the model says |
| Unnoticed viewing | Menubar indicator on the Mac while streaming or running; desktop logs every session |
| Free LLM tiers logging data | Setup wizard warns; "Private mode" forces Ollama only |
| Supply chain | Pin versions and use hash-locked installs (LiteLLM especially) |

## Defaults
- Screen stream: off until a phone asks for it.
- Allowed working directories: `~` minus `~/Library`, `~/.ssh` and `~/.deskpilot`.
- Audit log: `~/.deskpilot/audit.log` (JSON lines: time, tool, args, approved, result summary).

## Permission rules per phone

Each paired phone can be limited to some folders (`desktop/deskpilot_agent/policy.py`). A folder rule has a
level, each including the ones before it: **none** (doesn't exist for the phone) < **view** (names, sizes,
dates) < **read** (open, search inside, send to the phone) < **write** (create and change; deleting is a
separate `delete` flag). The deepest matching rule wins, anything no rule covers is `none`, symlinks are
judged by their target, and `blocked_paths` always win. Presets: `owner` (full access, the default for a phone
without rules), `trusted` (home: write, no deleting), `viewer` (home: view), `guest` (only
`~/Downloads/Lapwing`, so files can still be sent to the computer).

Enforced in code, not by the model: every file tool resolves paths through `_PathTool._resolve`, searches
skip what they may not see, uploads from the phone need `write` on the inbox, and tools that could get around
folder rules (`run_shell`, `run_applescript`, `open_in_terminal`, MCP tools; `Tool.bypasses_rules`) are off
for any phone without full access. The agent gets the rules in plain words with each request (hidden folders
aren't named) and is told not to work around them. Denials go to the audit log.

Changing rules (`lapwing policy`, or the panel's `policy_get` / `policy_set`): tightening applies at once;
loosening needs someone at the computer: Touch ID (or an Apple Watch), which works any time, or, only while
no phone has the app open (`~/.deskpilot/phone_online`), the Mac password, Windows Hello or a plain
confirmation. Anything a phone could type or click through take-over doesn't count while it's connected.
Rules live in `~/.deskpilot/policies.json` with its SHA-256 in the keychain; a file changed or deleted outside
Lapwing locks every phone out of every folder until the rules are set again.

**Apps** use the same levels: **none** (can't be opened; its windows are blacked out on the live screen and
in the agent's screenshots; no input reaches it), **view** (visible, no clicks or typing), **read** (the agent
may open it and read its controls), **write** (full control: the agent's clicks and typing, and take-over).
Rules name an app by bundle id, Windows program or name (`lapwing policy app Spotify write`); others get
`apps_default` (`lapwing policy apps-default view`). For any phone without full access, Lapwing's own windows
are always `none` and Finder, File Explorer and terminals at most `view` (they'd reach any folder). Checks:
`tools/appcheck.py` (open_app, app_control, media, open_url, ui_*, screen_click/scroll, screenshots),
`RemoteControl.guard` in `stream/control.py` (take-over: the app under a click, the front app for typing; a
drag that starts on a blocked app is dropped), and `_Grabber._hide` in `stream/screen.py` (the live screen).
`appwin.py` says which app owns which window. Every phone watching sees the same stream, so an app hidden
from any paired phone is hidden from all; rule changes reach the live screen within 2 s.

Known gaps: an app at `write` reaches whatever it can reach itself (its Open dialog, a built-in terminal),
so give `write` only to apps you'd let the phone use fully. Mission Control, App Exposé, the app switcher and
Windows' Alt+Tab / Task View draw window thumbnails that aren't in the window list, so a hidden app can show
there. Windows Hello and the Windows window lookups haven't been tested on a real PC yet.

**Clipboard:** copy and paste work for every phone whatever its rules (not while paused), with two limits in
`clipboard.py`: "paste" presses ⌘V / Ctrl+V only when the phone may use the front app fully (elsewhere the
text is only copied), and text a password manager copied (marked `org.nspasteboard.ConcealedType` on macOS,
`ExcludeClipboardContentFromMonitorProcessing` / `Clipboard Viewer Ignore` on Windows) goes only to a phone
with full access. Neither counts toward pausing; both show in Activity.

**Guarding:** each refusal counts against the phone; 5 within 10 minutes (`policy.PAUSE_AFTER`,
`PAUSE_WINDOW_S`) **pause** it: everything is `none` (no folders, no apps, the live screen dark, no take-over),
the running task stops, the phone is told, and the computer shows a notification. Refusals of take-over input
come from the screen process (`{"ev": "denied"}`). Pausing is tightening; resuming is loosening.

**Managing rules:** only on the computer. The panel's Permissions page (Lapwing menu → Permissions…) edits
each phone's preset, folders, apps (searching the apps installed here) and default, and pauses or resumes it;
`lapwing policy` does the same from a terminal. The phone gets its own rules as `policy.state` (without the
names of hidden folders and apps) and shows them read-only, with what it can and can't do; it has no way to
ask for or change anything.

## Accounts

Email + password (bcrypt). Sessions last 30 days; deleting the account (password required) revokes every
laptop on it and invalidates its sessions. Sign-in is rate-limited per email and per IP, and unknown emails
take as long as wrong passwords (no account probing). A laptop has no account of its own: it joins the
account of the first phone that scans its QR code.

## End-to-end encryption (from the first message)

Pairing is the key exchange; there is no unencrypted mode.

1. The laptop has a long-term X25519 identity (macOS Keychain). `lapwing pair` / **Pair a phone** shows a
   QR code: `lapwing://pair?u=<server>&o=<offer>&t=<claim token>&x=<secret>&k=<laptop key>&n=<name>`.
   The laptop sends the backend only **hashes** of the claim token and of its future device token.
2. The signed-in phone scans it, derives the pair key `K = HKDF(X25519(phone, laptop) ‖ x, salt =
   SHA-256(transcript))` and claims the offer with its public key and `HMAC(x, transcript)`.
3. The laptop long-polls the offer, receives the phone's key + MAC, and accepts only if the MAC verifies.
   The backend never sees `x` or a private key, so it can neither read traffic nor swap in its own key.

Each phone has its **own** pair key (removing a phone doesn't affect the others). From `K`: one AES-256-GCM
key per direction for messages (`msg p2d` / `msg d2p`) and for take-over input (`input p2d` / `input d2p`).
Messages are `e2ee.msg {from|to: phone_id, c}`; the associated data binds device id, phone id and
direction; a random id + timestamp inside reject replays and anything older than 5 minutes. The backend
relays only `e2ee.msg`. Live video uses a **new random key per streaming session**, sent to each phone over
its own channel, so a removed phone can't watch later sessions.

What the backend still sees: which account owns which laptop, laptop names (shown in the device list),
that devices talk, message sizes and timing. The laptop and phone see everything (they're the endpoints).

### Browsers (the web client at `<server>/app`)

A browser is paired like a phone, from the link the panel shows (Devices → **Pair a browser…**):
`<server>/app/pair#…` with the same fields as the phone's QR. The fields sit in the URL **fragment**, which a
browser never sends to a server, and the page removes it from the address bar and history at once. The
access is chosen in the panel *before* the link is made and is in force before the browser can connect.
Pairing a new phone keeps browsers; each browser has its own key and rules, like each phone.

In the browser, the X25519 key is made with WebCrypto as **non-extractable** and kept in IndexedDB, and only
the four channel keys derived from the pair key are stored, also non-extractable: page script can use them
but can't read them out. The pages are served with a strict Content-Security-Policy (scripts only from the
server itself; connections only to it and LiveKit; no framing; no referrer), and the server refuses a
WebSocket whose `Origin` is another website, so a stolen sign-in token can't be used from another site.

**Known limit:** as with every end-to-end encrypted web app, the browser runs the JavaScript the server sends.
Whoever controls the server could serve a page that misuses that browser's keys. What it could do is bounded
by that browser's permission rules on the computer, and it can't touch phones or other browsers. The phone
app doesn't have this weakness (its code is installed, not fetched). Give a browser only the access you
need, and remove browsers you no longer use (Devices → Remove).

#### Added by the phone

A browser can also be added from the phone (Pair with a computer → **Use my phone** in the browser; **Add a
browser** on the phone). The browser's key and a fresh secret go from its screen to the phone's camera, and
from the phone to each laptop inside the phone's end-to-end encrypted channel, so the server can't swap the
key. Each laptop answers through the server with its own key and an HMAC made with that secret; the server
never sees the secret, so it can't forge an answer or slip in a key of its own. The browser gets a copy of the
phone's rules at that moment, never more; loosening them later still needs the computer. A paused phone, a
browser or a guest can't add browsers. The computer shows a notification and lists the browser as "added by
<phone>", so it can be removed there.

### File browser

The browser's Files panel lists, downloads, uploads, renames, makes folders and moves to the Trash directly,
without the agent, and is held to exactly the same folder rules as the agent's file tools: names only at `view`,
downloads at `read`, changes at `write`, Trash only with `delete` (never a permanent delete). Paths are resolved
before the check (links and `..` can't step outside), the blocked folders stay off-limits, nothing is ever
overwritten, and hidden folders don't appear. Refusals count toward pausing that browser.

### Invites (guests, no account)

An invite lets one person watch this computer for 30 min, 1 h or 4 h, and use only the apps picked for it
(Devices → **Invite someone…**, or `lapwing invite`). It can be made only at the computer. The link's secret
and the computer's key are in the fragment; the server holds only a hash of a token derived from the secret,
so the server (or anyone who reads its database) can't join. Having the link isn't enough: the guest proves
it holds the secret with a MAC over its own key, and **the person at the computer must press Let in**. One
guest per invite; while it is in, the menu bar / tray turns red and a bar on screen shows "<name> is watching
your screen" with **Stop**. A guest has its own key and rules (every app visible except Lapwing, the invite's
apps usable, no folders, no chat, no files, no AI), can't do anything else even if its page is altered, and
loses its key and the video key when it ends. The server limits wrong tokens per address.

Anyone who has the link before it is used can ask to join, so send it only to the person you mean, and stop
it if you're not expecting a request.

Manage: `lapwing phones` (list), `lapwing phones --remove <id>`, `lapwing unpair` (forget all keys).
Implementation: `desktop/deskpilot_agent/e2ee.py`, `pair.py`, `connection/secure.py`,
`mobile/lib/core/e2ee.dart`, `pairing.dart`, `web/src/e2ee.ts`, `pair.ts`, `store.ts`, `guest.ts`, `invites.py`, `guests.py`,
`backend/internal/pairing`, `backend/internal/httpapi/webapp.go`; shared test vectors in
`desktop/tests/test_e2ee.py`, `mobile/test/e2ee_test.dart` and `web/src/e2ee.test.ts`.
