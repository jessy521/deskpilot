"""Outbound WebSocket to the backend with auto-reconnect (exponential backoff)."""
from __future__ import annotations

import asyncio
import logging
import random
from collections.abc import Awaitable, Callable

import websockets

from ..protocol import envelope, parse

log = logging.getLogger(__name__)

Handler = Callable[[dict], Awaitable[None]]


class Removed(Exception):
    """The backend no longer accepts this laptop's token: it was removed from its account."""


class ControlChannel:
    def __init__(self, server_url: str, token: str, on_message: Handler):
        ws_url = server_url.replace("https://", "wss://").replace("http://", "ws://")
        self.url = f"{ws_url.rstrip('/')}/ws/device"
        self.token = token
        self.on_message = on_message
        self._ws: websockets.ClientConnection | None = None
        self._send_lock = asyncio.Lock()
        # keep strong refs so in-flight handler tasks aren't garbage-collected mid-run
        self._tasks: set[asyncio.Task] = set()

    async def send(self, type_: str, payload: dict | None = None, session_id: str | None = None) -> None:
        if self._ws is None:
            log.debug("dropping %s: not connected", type_)
            return
        async with self._send_lock:
            try:
                await self._ws.send(envelope(type_, payload, session_id))
            except websockets.ConnectionClosed:
                pass

    async def run_forever(self) -> None:
        backoff = 1.0
        while True:
            try:
                async with websockets.connect(
                    self.url,
                    additional_headers={"Authorization": f"Bearer {self.token}"},
                    ping_interval=20,
                    ping_timeout=20,
                    max_size=4 << 20,  # voice clips
                ) as ws:
                    self._ws = ws
                    backoff = 1.0
                    log.info("connected to %s", self.url)
                    async for raw in ws:
                        env = parse(raw)
                        if env:
                            # don't block the read loop on long agent work
                            task = asyncio.create_task(self._dispatch(env))
                            self._tasks.add(task)
                            task.add_done_callback(self._tasks.discard)
            except websockets.InvalidStatus as e:
                if e.response.status_code == 401:
                    raise Removed() from e
                log.warning("connection refused: %s", e)
            except (OSError, websockets.WebSocketException) as e:
                log.warning("connection lost: %s", e)
            finally:
                self._ws = None
            delay = min(backoff, 30) + random.uniform(0, 1)
            log.info("reconnecting in %.1fs", delay)
            await asyncio.sleep(delay)
            backoff *= 2

    async def _dispatch(self, env: dict) -> None:
        try:
            await self.on_message(env)
        except Exception:
            log.exception("handler failed for %s", env.get("type"))
