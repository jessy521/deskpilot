"""Pair this laptop with a phone via a QR code (see e2ee.py for why this is safe against the backend).

  deskpilot pair           → shows a QR code in the terminal; scan it with the DeskPilot app
  deskpilot pair --json    → the same as JSON lines, for the menu bar app to draw its own QR window

Used for the first phone (which also puts this laptop on that phone's account) and for adding more phones.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import os
import platform
import socket
import time
from collections.abc import Callable
from urllib.parse import quote, urlencode

import httpx

from . import e2ee
from .config import Settings, device_token, set_secret

log = logging.getLogger(__name__)


class PairingError(Exception):
    pass


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def laptop_name() -> str:
    name = socket.gethostname().removesuffix(".local")
    if platform.system() == "Darwin":
        try:
            import subprocess

            out = subprocess.run(["scutil", "--get", "ComputerName"], capture_output=True, text=True, timeout=3)
            name = out.stdout.strip() or name
        except (OSError, subprocess.SubprocessError):
            pass
    return name[:60]


async def pair(settings: Settings, on_qr: Callable[[str, float], None],
               http: httpx.AsyncClient | None = None) -> e2ee.Phone:
    """Show a QR (via on_qr(url, expires_at)) and wait until a phone scans it. Returns the new phone."""
    identity = e2ee.load_identity()
    laptop_pub = e2ee.raw_pub(identity)
    claim_token = e2ee.b64ue(os.urandom(18))
    secret = os.urandom(16)
    existing = device_token() if settings.device_id else None
    new_token = None if existing else e2ee.b64ue(os.urandom(32))
    name = laptop_name()
    server = settings.server_url.rstrip("/")

    body = {"token_hash": _sha(claim_token), "name": name, "os": platform.system().lower()}
    headers = {}
    if new_token:
        body["device_token_hash"] = _sha(new_token)
    else:
        headers["Authorization"] = f"Bearer {existing}"

    own = http is None
    http = http or httpx.AsyncClient(timeout=40)
    try:
        r = await http.post(f"{server}/api/pairing/offer", json=body, headers=headers)
        if r.status_code != 200:
            raise PairingError(r.json().get("error", r.text) if r.content else f"HTTP {r.status_code}")
        offer = r.json()
        offer_id = offer["offer_id"]
        # Everything the phone needs. The secret (x) and laptop key (k) never go to the backend.
        url = "deskpilot://pair?" + urlencode({
            "v": 1, "u": server, "o": offer_id, "t": claim_token,
            "x": e2ee.b64ue(secret), "k": e2ee.b64ue(laptop_pub), "n": name}, quote_via=quote)
        expires = time.time() + 600
        on_qr(url, expires)

        poll_token = new_token or existing
        while time.time() < expires:
            r = await http.get(f"{server}/api/pairing/offer/{offer_id}",
                               headers={"Authorization": f"Bearer {poll_token}"})
            if r.status_code == 404:
                raise PairingError("the pairing code expired; run pairing again")
            r.raise_for_status()
            res = r.json()
            if res.get("status") == "claimed":
                return _finish(settings, identity, laptop_pub, secret, offer_id, res, new_token)
        raise PairingError("nobody scanned the code in time; run pairing again")
    finally:
        if own:
            await http.aclose()


def _finish(settings: Settings, identity, laptop_pub: bytes, secret: bytes, offer_id: str, res: dict,
            new_token: str | None) -> e2ee.Phone:
    p = res["phone"]
    phone_pub, mac = e2ee.b64d(p["pub"]), e2ee.b64d(p["mac"])
    if len(phone_pub) != 32 or not hmac.compare_digest(mac, e2ee.claim_mac(secret, offer_id, laptop_pub, phone_pub)):
        # only something that saw the QR could make this MAC: refuse anything else
        raise PairingError("the phone's proof didn't match — pairing refused (the code may have been tampered with)")
    key = e2ee.pair_key(e2ee.x25519_shared(identity, phone_pub), secret, offer_id, laptop_pub, phone_pub)
    pid = e2ee.phone_id(phone_pub)
    # One phone per laptop: pairing a new one replaces the old, whose key is forgotten here, so it can't
    # connect any more (it's told "not paired"). A phone can still pair with as many laptops as it likes.
    old = [ph.name for k, ph in e2ee.load_phones().items() if k != pid]
    if old:
        log.info("pairing replaced %s", ", ".join(old))
    phones = {pid: e2ee.Phone(id=pid, name=(p.get("name") or "Phone")[:60], pub=p["pub"], key=e2ee.b64e(key),
                              added=int(time.time()))}
    e2ee.save_phones(phones)
    if new_token:  # first phone: this laptop is now on that phone's account
        set_secret("device_token", new_token)
        settings.device_id = res["device_id"]
        settings.save()
    return phones[pid]


def forget_pairing(settings: Settings) -> None:
    """This laptop is no longer on an account: forget its phones and device token (its own identity key
    stays, so pairing again is just scanning a new code)."""
    import keyring

    for name in (e2ee.PHONES, "device_token"):
        try:
            keyring.delete_password("deskpilot", name)
        except keyring.errors.PasswordDeleteError:
            pass
    settings.device_id = None
    settings.save()


def run_cli(settings: Settings, as_json: bool = False) -> None:
    import json
    import sys

    def show(url: str, expires: float) -> None:
        if as_json:
            print(json.dumps({"event": "qr", "url": url, "expires_at": expires}), flush=True)
            return
        try:
            import segno

            segno.make(url, error="m").terminal(compact=True)
        except ImportError:
            pass
        print("\nScan this with the DeskPilot app (Pair laptop → Scan). It expires in 10 minutes.")
        print(f"No camera? Paste this link in the app instead:\n{url}\n", flush=True)

    try:
        phone = asyncio.run(pair(settings, show))
    except (PairingError, httpx.HTTPError) as e:
        if as_json:
            print(json.dumps({"event": "error", "message": str(e)}), flush=True)
        else:
            print(f"Pairing failed: {e}", file=sys.stderr)
        raise SystemExit(1) from e
    if as_json:
        print(json.dumps({"event": "paired", "phone": phone.name, "phone_id": phone.id}), flush=True)
    else:
        print(f"Paired ✓  {phone.name} can now reach this laptop, end-to-end encrypted.")
