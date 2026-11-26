"""Ask the phone for approval before risky tool calls; deny on timeout."""
from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable
from typing import Any

from .config import AUDIT_LOG

Send = Callable[..., Awaitable[None]]


class ApprovalBroker:
    def __init__(self, send: Send, timeout_s: int = 120):
        self._send = send
        self._timeout = timeout_s
        self._pending: dict[str, asyncio.Future[bool]] = {}
        self._requests: dict[str, tuple[dict[str, Any], str | None]] = {}  # call_id -> (request, session)
        self._remembered: set[str] = set()  # tool names approved "for this session"

    def pending_requests(self) -> list[tuple[dict[str, Any], str | None]]:
        """Approval requests still waiting for an answer, to send again to a phone that reconnected."""
        return [r for cid, r in self._requests.items() if cid in self._pending and not self._pending[cid].done()]

    async def request(self, call_id: str, name: str, args: dict[str, Any], risk: str, reason: str,
                      session_id: str | None) -> bool:
        if name in self._remembered and risk != "high":
            return True
        fut: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
        self._pending[call_id] = fut
        req = {"call_id": call_id, "name": name, "args": args, "risk": risk, "reason": reason}
        self._requests[call_id] = (req, session_id)
        await self._send("agent.status", {"state": "waiting_approval", "detail": name}, session_id)
        await self._send("approval.request", req, session_id)
        try:
            return await asyncio.wait_for(fut, self._timeout)
        except TimeoutError:
            return False
        finally:
            self._pending.pop(call_id, None)
            self._requests.pop(call_id, None)

    def resolve(self, payload: dict[str, Any], tool_name: str | None = None) -> None:
        fut = self._pending.get(payload.get("call_id", ""))
        if fut and not fut.done():
            approved = bool(payload.get("approved"))
            if approved and payload.get("remember") and tool_name:
                self._remembered.add(tool_name)
            fut.set_result(approved)

    def cancel_all(self) -> None:
        for fut in self._pending.values():
            if not fut.done():
                fut.set_result(False)


def audit(entry: dict[str, Any]) -> None:
    AUDIT_LOG.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    entry = {"t": time.strftime("%Y-%m-%dT%H:%M:%S"), **entry}
    with AUDIT_LOG.open("a") as f:
        f.write(json.dumps(entry, default=str) + "\n")
