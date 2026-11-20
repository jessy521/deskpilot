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

## End-to-end encryption

Set up once per phone, **while at the Mac**, from the banner in the app ("Secure").

1. Phone and Mac exchange fresh X25519 keys through the backend and each derive a 6-digit code
   from the shared secret (HKDF-SHA256 over a transcript of both public keys and the device id).
2. The Mac shows the code in a dialog; you click **Allow** only if the phone shows the same code.
   A key swapped by anyone in the middle (including a compromised VM) produces different codes.
3. The Mac sends its 32-byte device key **K** sealed for that phone (AES-256-GCM). Every approved phone
   gets the same K. It is stored in the macOS Keychain and the iOS Keychain; the backend never sees it.

From K both sides derive: a message key per direction (`msg p2d` / `msg d2p`), input keys for take-over
(`input p2d` / `input d2p`) and the LiveKit frame-encryption key (`media`). Every sealed message carries a
random id and timestamp; the receiver rejects replays and anything older than 5 minutes, and uses the
device id + direction as AES-GCM associated data so messages can't be reflected or moved between laptops.

After the first phone is approved (`e2ee_enabled: true` in `~/.deskpilot/config.yaml`) the Mac accepts
phone commands **only** when encrypted, and LiveKit relays video it cannot decode.

What stays visible to the backend: that a phone and laptop are talking, message sizes and timing, and the
LiveKit room name. What the Mac still sees in plain text: everything (it's the endpoint).

Lost phone or want to start over: `deskpilot e2ee-reset` on the Mac deletes K; every phone sets up again.
Implementation: `desktop/deskpilot_agent/e2ee.py`, `connection/secure.py`, `mobile/lib/core/e2ee.dart`;
shared test vectors in `desktop/tests/test_e2ee.py` and `mobile/test/e2ee_test.dart`.
