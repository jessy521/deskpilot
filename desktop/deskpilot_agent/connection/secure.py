"""Encrypted messaging with the phone on top of the backend WebSocket (see e2ee.py for the scheme).

Once a phone has been approved on this Mac (`e2ee_enabled`), the laptop:
- sends every message as `e2ee.msg` (except the few handshake/keepalive types below),
- accepts phone commands only inside `e2ee.msg`, so a compromised backend can't inject them,
- uses the same device key for the live video and take-over input.
"""
from __future__ import annotations

import asyncio
import logging
import subprocess
from collections.abc import Awaitable, Callable

from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from .. import e2ee
from ..config import Settings

log = logging.getLogger(__name__)

RawSend = Callable[..., Awaitable[None]]
Confirm = Callable[[str], Awaitable[bool]]

CLEAR_OUT = {"e2ee.offer", "e2ee.key", "e2ee.denied", "pong"}   # laptop → phone, never secret
CLEAR_IN = {"e2ee.hello", "ping"}                             # phone → laptop, allowed unencrypted


async def mac_dialog(code: str) -> bool:
    """Ask the person at the Mac to confirm the code their phone shows. Deny on timeout."""
    pretty = f"{code[:3]} {code[3:]}"
    script = (
        'display dialog "Your phone wants to connect to DeskPilot with end-to-end encryption.\\n\\n'
        f'Click Allow only if your phone shows this code:\\n\\n{pretty}" '
        'with title "DeskPilot" buttons {"Deny", "Allow"} default button "Deny" '
        'cancel button "Deny" with icon caution giving up after 120'
    )

    def run() -> bool:
        out = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=130)
        return "button returned:Allow" in out.stdout and "gave up:true" not in out.stdout

    try:
        return await asyncio.to_thread(run)
    except (OSError, subprocess.SubprocessError):
        return False


class SecureLink:
    def __init__(self, settings: Settings, raw_send: RawSend, confirm: Confirm = mac_dialog,
                 key_loader: Callable[[], bytes | None] = e2ee.load_device_key,
                 key_creator: Callable[[], bytes] = e2ee.create_device_key):
        self.settings = settings
        self.device_id = settings.device_id or ""
        self.raw_send = raw_send
        self.confirm = confirm
        self._create_key = key_creator
        self._load_key = key_loader
        key = key_loader() if settings.e2ee_enabled else None
        self.keys: e2ee.DeviceKeys | None = e2ee.DeviceKeys(key, self.device_id) if key else None
        self._busy = False
        self.on_keys_changed: Callable[[], None] = lambda: None
        if settings.e2ee_enabled and not key:
            log.warning("e2ee: enabled in config but the device key is missing; phones must set up again")

    @property
    def enabled(self) -> bool:
        return self.keys is not None

    async def send(self, type_: str, payload: dict | None = None, session_id: str | None = None) -> None:
        if self.keys is None or type_ in CLEAR_OUT:
            await self.raw_send(type_, payload, session_id)
            return
        box = self.keys.seal_json({"type": type_, "payload": payload or {}, "session_id": session_id}, "d2p")
        await self.raw_send("e2ee.msg", {"c": box}, session_id)

    async def receive(self, env: dict) -> dict | None:
        """Returns the envelope to act on, or None if it was handled here or must be dropped."""
        t, p, sid = env.get("type"), env.get("payload") or {}, env.get("session_id")
        if t == "e2ee.hello":
            await self._handshake(p, sid)
            return None
        if t == "e2ee.msg":
            if self.keys is None:
                await self.raw_send("error", {"code": "e2ee_not_set_up", "message": "Encryption isn't set up "
                                              "on this laptop yet. Set it up from the phone."}, sid)
                return None
            try:
                inner = self.keys.open_json(str(p.get("c", "")), "p2d")
            except ValueError as e:
                log.warning("e2ee: dropped message (%s)", e)
                return None
            return {"type": inner.get("type"), "payload": inner.get("payload") or {},
                    "session_id": inner.get("session_id")}
        if self.keys is not None and t not in CLEAR_IN:
            log.warning("e2ee: refused unencrypted %s", t)
            await self.raw_send("error", {"code": "e2ee_required", "message": "This laptop only accepts "
                                          "end-to-end encrypted messages. Set up encryption at your Mac."}, sid)
            return None
        return env

    async def _handshake(self, p: dict, sid: str | None) -> None:
        hid = p.get("hid")
        if self._busy:
            await self.raw_send("e2ee.denied", {"hid": hid, "reason": "busy"}, sid)
            return
        try:
            phone_pub = e2ee.b64d(str(p.get("pub", "")))
            if len(phone_pub) != 32:
                raise ValueError("bad key")
        except ValueError:
            await self.raw_send("e2ee.denied", {"hid": hid, "reason": "bad request"}, sid)
            return
        self._busy = True
        try:
            priv = X25519PrivateKey.generate()
            desk_pub = e2ee.raw_pub(priv)
            hk = e2ee.handshake_keys(e2ee.x25519_shared(priv, phone_pub), self.device_id, phone_pub, desk_pub)
            await self.raw_send("e2ee.offer", {"hid": hid, "pub": e2ee.b64e(desk_pub)}, sid)
            log.info("e2ee: phone asked to set up encryption; confirm code on this Mac")
            if not await self.confirm(hk.code):
                log.info("e2ee: setup denied on the Mac")
                await self.raw_send("e2ee.denied", {"hid": hid, "reason": "denied on the Mac"}, sid)
                return
            # every approved phone gets the same device key, so they all see the same encrypted stream
            key = self._load_key() or self._create_key()
            box = e2ee.seal(hk.wrap_key, key, hk.transcript)
            first = self.keys is None
            self.keys = e2ee.DeviceKeys(key, self.device_id)
            if not self.settings.e2ee_enabled:
                self.settings.e2ee_enabled = True
                self.settings.save()
            await self.raw_send("e2ee.key", {"hid": hid, "box": e2ee.b64e(box)}, sid)
            log.info("e2ee: enabled — phone approved%s", " (first phone)" if first else "")
            if first:
                self.on_keys_changed()
        finally:
            self._busy = False
