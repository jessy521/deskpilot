# Pair a browser with the phone — design

Status: approved 2026-12-09. Builds section 2 of `2026-12-04-browser-client-design.md`, with one change: the
phone can add the browser to several computers at once.

## Why

Today a browser is paired at the computer (Devices → Pair a browser…). When you are at another computer
and the one you want to reach is elsewhere, that doesn't help. The phone is already paired with every
computer, so it can vouch for a new browser.

## What the user does

1. New computer: `/app`, sign in, **Pair with a computer** → **Use my phone**. The page shows a QR and
   "Waiting for your phone…" (10 minutes, then "The code expired" with **Make a new code**).
2. Phone: **Your laptops** → ⋮ → **Add a browser**, scan the QR.
3. The phone lists the computers it is paired with, each with a tick box. Online ones are ticked; offline
   ones are shown greyed out ("offline"). **Add**.
4. The phone reports each result ("Added to MacBook Pro", "vivobook refused: this phone is paused").
5. The browser shows "Paired with MacBook Pro, vivobook" as answers arrive, then **Open my computers**.
6. Each computer notifies: "Your phone added a browser: Chrome on Mac", and lists it under Devices as a
   browser "added by iPhone".

## Protocol

### The QR (browser → phone)

`lapwing://add-browser?v=1&u=<server>&r=<request id>&k=<browser pub>&x=<secret>&n=<browser name>`

- `k`: the browser's existing X25519 identity public key (32 bytes, base64url), the same key it uses for
  pairing at the computer.
- `x`: a fresh 16-byte secret, made for this request only, never sent to the server.
- `r`: the mailbox id from the server (below).
- `n`: the browser's name (`browserName()`, e.g. "Chrome on Mac").

### The mailbox (server)

A rendezvous so the computers' answers reach a browser that has no channel yet. It holds nothing secret.

- `POST /api/pairing/requests` (user session): makes `{id, expires_at}`; 10 minutes; owned by that user.
  At most 3 open per user; rate-limited per user and IP like pairing offers.
- `GET /api/pairing/requests/{id}?after=<n>` (user session, owner only): long-poll up to 25 s; returns
  the answers so far `[{device_id, name, laptop_pub, mac}]` and whether it has expired.
- `POST /api/pairing/requests/{id}/answer` (device token): a computer posts its answer. Accepted only if
  the device belongs to the request's owner, the request is open, and that device hasn't answered yet.
  At most 20 answers.
- In memory (like pairing offers); lost on restart, which only means making a new code.

### Phone → computer (encrypted, over the phone's existing channel)

`browser.add {request, pub, secret, name}` → the computer answers the phone with
`browser.added {name}` or `browser.refused {error}`.

The computer refuses when:
- the sender isn't a `phone` (a browser or guest can't add browsers);
- the phone is paused;
- `pub` isn't 32 bytes, `secret` isn't 16 bytes, or `name`/`request` are missing or too long;
- that browser key is already paired here (then it answers the mailbox again, so the browser still
  learns of it, and tells the phone "already added").

Otherwise it:
1. derives the pair key exactly as in pairing, with the request id in place of the offer id:
   `pair_key(X25519(computer, browser), secret, request, computer_pub, browser_pub)`;
2. sets the browser's rules to a copy of the phone's rules (`policy.for_phone(phone)`), in force before
   the browser is known, so it never connects with more; paused state is not copied (the phone wasn't
   paused, or it would have been refused);
3. saves it as `kind: browser` with `added_by: <phone id>` and `added_by_name: <phone name>`;
4. audits it, logs `browser added by <phone>: <name>` (the panel and menu bar show the notification);
5. posts its answer to the mailbox: `{laptop_pub, name, mac}` where
   `mac = HMAC(secret, "intro|" + transcript(request, computer_pub, browser_pub))`;
6. replies `browser.added` to the phone.

### The browser

It long-polls the mailbox until it expires or the person leaves. For each new answer it checks
`mac` with its secret (the server can't make it: it never saw the secret), derives the same pair key, and
saves the computer exactly as pairing at the computer does (`saveComputer`). A wrong MAC is ignored and
shown as "A computer's answer didn't check out; it was ignored".

## Why it's safe

- The browser's key reaches the computer only through the phone's encrypted channel: the server can't
  swap it.
- The computer's key reaches the browser through the server, but bound by a MAC under a secret the
  server never sees: a server that swaps it can't make a valid MAC.
- The secret travels in the QR (screen to camera) and inside the phone's encrypted channel only.
- The new browser gets at most the phone's rules at that moment. Loosening later still needs the
  computer. A paused phone can't add anything.
- The mailbox is owned by one account; only that account's computers can answer it, and only its
  browser session can read it. It carries public keys, names and MACs.
- The person at the computer is told every time, and the browser shows as "added by iPhone", so they can
  remove it there.

## What changes where

**Server (Go):** `pairing` requests store (create, answer, wait, expire); the three endpoints; rate limits;
tests.

**Agent (Python):** `browser.add` in `runtime.py` (phones only, refused when paused); a function in
`pair.py` for steps 1–5; `Phone` gains `added_by` / `added_by_name`; the panel's Devices list shows "added
by"; the macOS menu bar app and Windows tray show the notification from the log line; tests.

**Web:** **Use my phone** in the pairing dialog: make the request, show the QR, long-poll, check, save,
list what was added; `pair.ts` gets `introMac` and `pairByPhone`; tests.

**Phone app (Flutter):** **Add a browser** in the ⋮ menu of Your laptops; the scanner (reusing the pairing
scanner) accepts `lapwing://add-browser`; the computer picker; for each ticked computer a short-lived
connection sends `browser.add` and waits up to 15 s for the answer; results list.

**Docs:** PROTOCOL.md (the QR, the mailbox, the two messages), SECURITY.md (why it's safe, above).

## Errors the person sees

- Browser: "The code expired" (Make a new code); "Couldn't reach the server"; a computer's answer that
  didn't check out (ignored, shown once).
- Phone: "That isn't a Lapwing browser code"; "The code is for another Lapwing server"; per computer:
  offline / refused (with the computer's reason) / didn't answer in time.

## Testing

- Go: request lifecycle, owner checks, one answer per device, limits, expiry, long-poll wakes on answer.
- Python: refused for browsers, guests and paused phones; rules copied (and not more); already-paired
  key; the MAC and key match the web's; the mailbox post.
- Web: `introMac` / pair key agree with Python's test vectors; a bad MAC is ignored; answers arriving one
  by one.
- Real: the ASUS's browser added to the MacBook and vivobook from the iPhone; then the browser opens each
  and the rules match the phone's.

## Not in this

Adding a browser from the browser (a browser vouching for another), and changing a browser's rules from
the phone. Both stay at the computer.
