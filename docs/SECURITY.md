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

## Accounts

Email + password (bcrypt). Sessions last 30 days; deleting the account (password required) revokes every
laptop on it and invalidates its sessions. Sign-in is rate-limited per email and per IP, and unknown emails
take as long as wrong passwords (no account probing). A laptop has no account of its own: it joins the
account of the first phone that scans its QR code.

## End-to-end encryption (from the first message)

Pairing is the key exchange; there is no unencrypted mode.

1. The laptop has a long-term X25519 identity (macOS Keychain). `deskpilot pair` / **Pair a phone** shows a
   QR code: `deskpilot://pair?u=<server>&o=<offer>&t=<claim token>&x=<secret>&k=<laptop key>&n=<name>`.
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

Manage: `deskpilot phones` (list), `deskpilot phones --remove <id>`, `deskpilot unpair` (forget all keys).
Implementation: `desktop/deskpilot_agent/e2ee.py`, `pair.py`, `connection/secure.py`,
`mobile/lib/core/e2ee.dart`, `pairing.dart`, `backend/internal/pairing`; shared test vectors in
`desktop/tests/test_e2ee.py` and `mobile/test/e2ee_test.dart`.
