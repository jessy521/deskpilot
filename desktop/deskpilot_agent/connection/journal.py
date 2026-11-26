"""Catch-up for phones that missed messages while their connection was down.

The backend only relays; it doesn't store anything. So the laptop numbers the messages that matter after the
fact (final answers, tool steps, errors) with a `seq` in their payload and keeps the recent ones. A phone that
reconnects sends `session.sync {after: <last seq it saw>}` and gets back:
  * every numbered message after that, in order,
  * the agent's current status (thinking / running a tool / idle),
  * approval requests that are still waiting for an answer,
  * `session.synced {seq}`, the newest number, so it knows where it stands.
Streamed text fragments aren't kept: the final answer carries the whole text.

Numbers start at the current time in milliseconds, so they keep increasing across restarts of the agent and
a phone never mistakes new messages for ones it already has.
"""
from __future__ import annotations

import time
from collections import deque
from collections.abc import Awaitable, Callable

Send = Callable[..., Awaitable[None]]

REPLAYED = frozenset({"chat.agent.done", "tool.call", "tool.result", "error"})
KEEP = 200  # messages
KEEP_S = 600  # seconds; the phone refuses sealed messages older than 5 minutes anyway, these are re-sealed


class Journal:
    def __init__(self, send: Send, pending_approvals: Callable[[], list[tuple[dict, str | None]]] = list):
        self._send = send
        self._pending_approvals = pending_approvals
        self.seq = int(time.time() * 1000)
        self._log: deque[tuple[int, float, str, dict, str | None]] = deque(maxlen=KEEP)
        self._status: tuple[dict, str | None] = ({"state": "idle"}, None)

    async def send(self, type_: str, payload: dict | None = None, session_id: str | None = None,
                   to: list[str] | None = None) -> None:
        """Send to phones like SecureLink.send, numbering and keeping the messages worth replaying. Replies
        meant for one phone (`to`) aren't kept: they answer something that phone asked just now."""
        payload = dict(payload or {})
        if type_ in REPLAYED and to is None:
            self.seq += 1
            payload["seq"] = self.seq
            self._log.append((self.seq, time.monotonic(), type_, payload, session_id))
        elif type_ == "agent.status" and to is None:
            self._status = (payload, session_id)
        await self._send(type_, payload, session_id, to=to)

    async def sync(self, after: int | None, phone: str) -> int:
        """Bring one phone up to date (see the module doc). `after` None: a phone that just opened the app has
        no history to fill in, so it gets only the current state. Returns how many messages were replayed."""
        to = [phone]
        replayed = 0
        if after is not None:
            now = time.monotonic()
            for seq, t, type_, payload, sid in list(self._log):
                if seq > after and now - t <= KEEP_S:
                    await self._send(type_, payload, sid, to=to)
                    replayed += 1
        status, sid = self._status
        await self._send("agent.status", status, sid, to=to)
        for req, sid in self._pending_approvals():
            await self._send("approval.request", req, sid, to=to)
        await self._send("session.synced", {"seq": self.seq}, None, to=to)
        return replayed
