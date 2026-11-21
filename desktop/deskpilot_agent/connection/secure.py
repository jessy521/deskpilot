"""Encrypted messaging with each paired phone on top of the backend WebSocket (see e2ee.py).

Only `e2ee.msg` carries content. Phone → laptop: `{from: phone_id, c}`; laptop → phone: `{to: phone_id, c}`,
sealed separately for every paired phone. Anything from an unknown phone, unencrypted, tampered or
replayed is dropped — a compromised backend can neither read nor inject commands.
"""
from __future__ import annotations

import logging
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
        """Re-read paired phones (e.g. after `deskpilot pair` added one while the agent was running)."""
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
        return self.keys.get(pid)

    async def send(self, type_: str, payload: dict | None = None, session_id: str | None = None,
                   to: list[str] | None = None) -> None:
        """Seal for each paired phone (or only `to`) and send."""
        if type_ == "pong":
            await self.raw_send("pong", {}, session_id)
            return
        for pid in (to or list(self.keys)):
            k = self.keys.get(pid)
            if k is None:
                continue
            box = k.seal_json({"type": type_, "payload": payload or {}, "session_id": session_id}, "d2p")
            await self.raw_send("e2ee.msg", {"to": pid, "c": box}, session_id)

    async def receive(self, env: dict) -> dict | None:
        """Returns the decrypted envelope (with `phone`) to act on, or None if dropped."""
        t, p, sid = env.get("type"), env.get("payload") or {}, env.get("session_id")
        if t == "ping":
            return env
        if t != "e2ee.msg":
            log.warning("dropped unencrypted %s", t)
            return None
        pid = str(p.get("from", ""))
        k = self.keys_for(pid)
        if k is None:
            log.warning("e2ee: message from a phone that isn't paired (%s)", pid[:8])
            await self.raw_send("e2ee.reject", {"to": pid, "reason": "This phone isn't paired with this laptop. "
                                                "Pair it again from the laptop."}, sid)
            return None
        try:
            inner = k.open_json(str(p.get("c", "")), "p2d")
        except ValueError as e:
            log.warning("e2ee: dropped message from %s (%s)", pid[:8], e)
            return None
        return {"type": inner.get("type"), "payload": inner.get("payload") or {},
                "session_id": inner.get("session_id"), "phone": pid}
