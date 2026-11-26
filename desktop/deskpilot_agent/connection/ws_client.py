"""Outbound WebSocket to the backend with auto-reconnect (exponential backoff, capped at a few seconds).

Messages sent while the connection is down wait in a small outbox and go out right after reconnecting, so an
answer that finishes during a network blip (Wi-Fi handover, laptop waking up) still reaches the phone.
"""
from __future__ import annotations

import asyncio
import logging
import random
import time
from collections import deque
from collections.abc import Awaitable, Callable

import websockets

from ..protocol import envelope, parse

log = logging.getLogger(__name__)

Handler = Callable[[dict], Awaitable[None]]


MAX_BACKOFF_S = 10  # a laptop waking from sleep or a router coming back should reconnect within seconds
OUTBOX_MAX = 500
# Phones refuse sealed messages older than 5 minutes (replay protection), so older ones aren't worth sending.
OUTBOX_MAX_AGE_S = 240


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
        self._outbox: deque[tuple[float, str]] = deque(maxlen=OUTBOX_MAX)

    @property
    def connected(self) -> bool:
        return self._ws is not None

    async def send(self, type_: str, payload: dict | None = None, session_id: str | None = None) -> None:
        data = envelope(type_, payload, session_id)
        if self._ws is None:
            if type_ not in ("pong", "ping"):  # liveness answers are meaningless later
                self._outbox.append((time.monotonic(), data))
            return
        async with self._send_lock:
            try:
                await self._ws.send(data)
            except websockets.ConnectionClosed:
                self._outbox.append((time.monotonic(), data))  # goes out after reconnecting

    async def _flush(self, ws: websockets.ClientConnection) -> None:
        """Send what queued up while disconnected, oldest first; drop what phones would refuse as too old."""
        now, sent = time.monotonic(), 0
        async with self._send_lock:
            while self._outbox:
                t, data = self._outbox[0]
                if now - t <= OUTBOX_MAX_AGE_S:
                    await ws.send(data)  # ConnectionClosed: the item stays queued for the next connection
                    sent += 1
                self._outbox.popleft()
        if sent:
            log.info("sent %d message(s) queued while disconnected", sent)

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
                    backoff = 1.0
                    log.info("connected to %s", self.url)
                    await self._flush(ws)  # before anything new, so the phone sees messages in order
                    self._ws = ws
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
            delay = min(backoff, MAX_BACKOFF_S) + random.uniform(0, 1)
            log.info("reconnecting in %.1fs", delay)
            await asyncio.sleep(delay)
            backoff *= 2

    async def _dispatch(self, env: dict) -> None:
        try:
            await self.on_message(env)
        except Exception:
            log.exception("handler failed for %s", env.get("type"))
