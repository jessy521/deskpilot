"""Encrypted messaging with each paired phone on top of the backend WebSocket (see e2ee.py).

Only `e2ee.msg` carries content. Phone → laptop: `{from: phone_id, c}`; laptop → phone: `{to: phone_id, c}`,
sealed separately for every paired phone. Anything from an unknown phone, unencrypted, tampered or
replayed is dropped — a compromised backend can neither read nor inject commands.
"""
from __future__ import annotations

import logging
import time
from collections.abc import Awaitable, Callable

from .. import e2ee
from ..config import Settings

log = logging.getLogger(__name__)

RawSend = Callable[..., Awaitable[None]]


class SecureLink:
    def __init__(self, settings: Settings, raw_send: RawSend,
                 phones_loader: Callable[[], dict[str, e2ee.Phone]] = e2ee.load_phones):
        self.settings = settings
        self.device_id = settings.device_id or ""
        self.raw_send = raw_send
        self._load = phones_loader
        self.phones: dict[str, e2ee.Phone] = {}
        self.keys: dict[str, e2ee.PairKeys] = {}
        self.reload()

    def reload(self) -> None:
        """Re-read paired phones (e.g. after `lapwing pair` added one while the agent was running)."""
        self.phones = self._load()
        for pid, ph in self.phones.items():
            if pid not in self.keys:
                self.keys[pid] = e2ee.PairKeys(e2ee.b64d(ph.key), self.device_id, pid)
        for pid in list(self.keys):
            if pid not in self.phones:
                del self.keys[pid]

    def keys_for(self, pid: str) -> e2ee.PairKeys | None:
        if pid not in self.keys:
            self.reload()
        ph = self.phones.get(pid)
        if ph is not None and ph.kind == "guest" and ph.expires <= time.time():
            return None  # an invite past its time: its guest's key is dead (also in the screen process)
        return self.keys.get(pid)

    async def send(self, type_: str, payload: dict | None = None, session_id: str | None = None,
                   to: list[str] | None = None) -> None:
        """Seal for each paired phone and browser (or only `to`) and send. Guests (invites) get only what's
        addressed to them (`to`), never what goes to everyone (chat, the agent's work, approvals)."""
        if type_ == "pong":
            await self.raw_send("pong", {}, session_id)
            return
        targets = to if to is not None else [pid for pid, ph in self.phones.items() if ph.kind != "guest"]
        for pid in targets:
            k = self.keys.get(pid)
            if k is None:
                continue
            ph = self.phones.get(pid)
            box = k.seal_json({"type": type_, "payload": payload or {}, "session_id": session_id}, "d2p")
            msg = {"to": pid, "c": box}
            if ph is not None and ph.kind == "guest":
                msg["invite"] = ph.invite  # the server delivers it to that invite's guest only
            await self.raw_send("e2ee.msg", msg, session_id)

    async def receive(self, env: dict) -> dict | None:
        """Returns the decrypted envelope (with `phone`) to act on, or None if dropped."""
        t, p, sid = env.get("type"), env.get("payload") or {}, env.get("session_id")
        if t == "ping":
            return env
        if t != "e2ee.msg":
            log.warning("dropped unencrypted %s", t)
            return None
        pid = str(p.get("from", ""))
        invite = str(p.get("invite", ""))  # set by the server on everything a guest sends
        k = self.keys_for(pid)
        ph = self.phones.get(pid)
        if ph is not None:
            is_guest = ph.kind == "guest"
            # a guest's key only through its own invite; a phone's or browser's key never through a guest link
            if is_guest != bool(invite) or (is_guest and ph.invite != invite):
                k = None
        if k is None:
            log.warning("e2ee: message from a client that isn't paired (%s)", pid[:8])
            reject = {"to": pid, "reason": "This device isn't paired with this computer. Pair it again from the "
                                           "computer."}
            if invite:
                reject = {"to": pid, "invite": invite, "reason": "This invite has ended."}
            await self.raw_send("e2ee.reject", reject, sid)
            return None
        try:
            inner = k.open_json(str(p.get("c", "")), "p2d")
        except ValueError as e:
            log.warning("e2ee: dropped message from %s (%s)", pid[:8], e)
            return None
        return {"type": inner.get("type"), "payload": inner.get("payload") or {},
                "session_id": inner.get("session_id"), "phone": pid}
