# Security model

You're exposing remote shell plus screen access to a laptop, so treat this as critical from v0.

## Threats and mitigations

| Threat | Mitigation |
|---|---|
| Stolen phone session | Short-lived JWT (12 h); device list allows instant revoke; biometric unlock in app (v1) |
| Rogue desktop pairing | 6-digit code, 5-min TTL, single use, rate-limited; created only by an authenticated phone |
| Device token leak | Stored in macOS Keychain (via `keyring`); only a SHA-256 hash is stored server-side |
| Backend compromise | v1: end-to-end encrypt chat payloads (X25519 key exchanged at pairing), so the backend only routes ciphertext |
| Destructive agent actions | Each tool declares `risk`: `low` auto-runs, `medium`/`high` require phone approval; deny on timeout; command denylist (`rm -rf /`, `sudo`, `mkfs`, `dd`, …) |
| Prompt injection (from files/web pages the agent reads) | Tool output is wrapped as untrusted data in the prompt; risky tools always need approval regardless of what the model says |
| Unnoticed viewing | Menubar indicator on the Mac while streaming or running; desktop logs every session |
| Free LLM tiers logging data | Setup wizard warns; "Private mode" forces Ollama only |
| Supply chain | Pin versions and use hash-locked installs (LiteLLM especially) |

## Defaults
- Screen stream: off until a phone asks for it.
- Allowed working directories: `~` minus `~/Library`, `~/.ssh` and `~/.deskpilot`.
- Audit log: `~/.deskpilot/audit.log` (JSON lines: time, tool, args, approved, result summary).
