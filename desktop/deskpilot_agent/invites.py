"""Invites: let one person watch (and maybe control some apps of) this computer for a while, from a browser link,
with no account. Made only at the computer (the panel or `lapwing invite`); see
docs/superpowers/plans/2026-12-08-invites.md for the protocol.

An invite is {id, secret, expiry, apps the guest may use}. The server gets only the id, the hash of the guest token
(derived from the secret) and the expiry; the secret travels in the link's fragment. The guest proves it saw the
link with a MAC over its public key; the person here then lets it in or not. A guest that's let in becomes a
temporary paired client (e2ee.Phone, kind "guest") with the invite's rules, until the invite ends.

Invites live in ~/.deskpilot/invites.json (0600; the agent's tools can't read ~/.deskpilot). The panel and the CLI
write it; the running agent watches it.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import quote, urlencode

import httpx

from . import e2ee
from .config import Settings, device_token

log = logging.getLogger(__name__)

PATH = Path.home() / ".deskpilot" / "invites.json"
STOP_FILE = Path.home() / ".deskpilot" / "guests.stop"  # the menu bar's / tray's Stop button
LENGTHS_MIN = (30, 60, 240)


class InviteError(Exception):
    pass


@dataclass
class Invite:
    id: str
    secret: str            # base64url, 16 bytes; never sent to the server
    expires: int           # unix seconds
    apps: dict[str, str] = field(default_factory=dict)  # app key -> name the guest may use (empty: watch only)
    created: int = 0
    guest: str = ""        # the guest's client id once let in
    guest_name: str = ""

    @property
    def expired(self) -> bool:
        return time.time() >= self.expires


# ---- the crypto (mirrors web/src/guest.ts) ----
def guest_token(secret: bytes) -> str:
    """What the guest shows the server; the server keeps only its SHA-256."""
    return e2ee.b64ue(e2ee.hkdf(secret, "guest token"))


def join_mac(secret: bytes, invite_id: str, laptop_pub: bytes, guest_pub: bytes) -> bytes:
    """The guest's proof that it saw the link: only the secret in the link's fragment can make it."""
    return hmac.new(secret, b"guest|" + e2ee.transcript(invite_id, laptop_pub, guest_pub), hashlib.sha256).digest()


def guest_key(identity, secret: bytes, invite_id: str, guest_pub: bytes) -> bytes:
    """The pair key with a guest, derived as for phones (X25519 + the secret), the invite id as the offer id."""
    laptop_pub = e2ee.raw_pub(identity)
    return e2ee.pair_key(e2ee.x25519_shared(identity, guest_pub), secret, invite_id, laptop_pub, guest_pub)


def rules(inv: Invite):
    """What a guest may do: see every app (Lapwing itself always hidden), use only the invite's apps, no folders."""
    from .policy import Policy

    return Policy(preset="invite", folders={}, apps_default="view",
                  apps={k: {"level": "write", "name": n} for k, n in inv.apps.items()})


# ---- the file ----
def load() -> list[Invite]:
    try:
        data = json.loads(PATH.read_text())
    except (OSError, ValueError):
        return []
    out = []
    for d in data if isinstance(data, list) else []:
        try:
            out.append(Invite(**d))
        except TypeError:
            continue
    return out


def save(invites: list[Invite]) -> None:
    PATH.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = PATH.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump([asdict(i) for i in invites], f)
    os.replace(tmp, PATH)


def get(invite_id: str) -> Invite | None:
    return next((i for i in load() if i.id == invite_id), None)


def update(inv: Invite) -> None:
    save([inv if i.id == inv.id else i for i in load()])


def link(settings: Settings, inv: Invite, computer_name: str) -> str:
    """The guest's link. Everything after # stays in the guest's browser: the secret (s), this computer's key (k),
    its device id (d, in the encryption's associated data), name (n) and OS (o, for shortcuts)."""
    import platform

    laptop_pub = e2ee.raw_pub(e2ee.load_identity())
    frag = urlencode({"s": inv.secret, "k": e2ee.b64ue(laptop_pub), "d": settings.device_id or "",
                      "n": computer_name, "o": platform.system().lower(), "c": "1" if inv.apps else "0"},
                     quote_via=quote)
    return f"{settings.server_url.rstrip('/')}/app/join/{inv.id}#{frag}"


# ---- making and ending (panel, CLI) ----
def make(settings: Settings, minutes: int, apps: dict[str, str] | None = None,
         http: httpx.Client | None = None) -> tuple[Invite, str]:
    """A new invite, registered with the server. Returns it and its link."""
    if minutes not in LENGTHS_MIN:
        raise InviteError(f"an invite lasts {', '.join(map(str, LENGTHS_MIN))} minutes")
    token = device_token()
    if not token:
        raise InviteError("this computer isn't paired yet")
    secret = os.urandom(16)
    inv = Invite(id=e2ee.b64ue(os.urandom(12)), secret=e2ee.b64ue(secret), expires=int(time.time()) + minutes * 60,
                 apps=dict(apps or {}), created=int(time.time()))
    body = {"id": inv.id, "token_hash": hashlib.sha256(guest_token(secret).encode()).hexdigest(),
            "expires_at": inv.expires}
    own = http is None
    http = http or httpx.Client(timeout=20)
    try:
        r = http.post(f"{settings.server_url.rstrip('/')}/api/invites", json=body,
                      headers={"Authorization": f"Bearer {token}"})
        if r.status_code != 200:
            raise InviteError(r.json().get("error", r.text) if r.content else f"HTTP {r.status_code}")
    finally:
        if own:
            http.close()
    save([*[i for i in load() if not i.expired], inv])
    from .pair import laptop_name

    return inv, link(settings, inv, laptop_name())


def stop(settings: Settings, invite_id: str, http: httpx.Client | None = None) -> None:
    """End an invite: off the list here (the agent then ends the guest's session) and on the server."""
    save([i for i in load() if i.id != invite_id])
    token = device_token()
    if not token:
        return
    own = http is None
    http = http or httpx.Client(timeout=20)
    try:
        http.delete(f"{settings.server_url.rstrip('/')}/api/invites/{invite_id}",
                    headers={"Authorization": f"Bearer {token}"})
    except httpx.HTTPError as e:
        log.warning("invites: couldn't remove %s on the server (%s); it ends at its expiry", invite_id, e)
    finally:
        if own:
            http.close()


def stop_all(settings: Settings) -> None:
    for inv in load():
        stop(settings, inv.id)
