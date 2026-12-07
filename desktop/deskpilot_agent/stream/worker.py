"""The live screen's own process: `python -m deskpilot_agent.stream.worker`, started by stream/process.py.

Screen capture, LiveKit (native code) and take-over input all run here, so if any of them crashes the
process (seen on Windows), the agent and chat keep running and the agent simply starts a new one.

Protocol: JSON lines. The agent writes commands to stdin: {"cmd": "start" | "stop" | "restart"}.
This process writes events to stdout:
  {"ev": "media_key", "key": ...}                       a new video key: the agent sends it to the phones
  {"ev": "state", "running": bool, "viewers": n, "media_key": ...}   whenever any of these change
  {"ev": "denied", "phone": id, "app": name}           take-over input the phone's rules refused
Logs go to stderr (shared with the agent's console / log). End of stdin means the agent is gone: quit.
It needs no secrets from the agent: it reads the pairing from the keychain itself.
"""
from __future__ import annotations

import asyncio
import contextlib
import faulthandler
import json
import logging
import sys
from collections.abc import Awaitable, Callable
from typing import Any, TextIO

log = logging.getLogger(__name__)

STATE_POLL_S = 0.25


async def serve(pub: Any, read_line: Callable[[], Awaitable[str]], emit: Callable[[dict], None]) -> None:
    """Apply commands to `pub` (a ScreenPublisher) until `read_line` returns "" (stdin closed)."""
    last: tuple | None = None

    def report() -> None:
        nonlocal last
        now = (pub.running, pub._viewers, pub.media_key)
        if now != last:
            last = now
            emit({"ev": "state", "running": now[0], "viewers": now[1], "media_key": now[2]})

    async def watch() -> None:  # the stream also starts/stops by itself (viewer left, restart)
        while True:
            report()
            await asyncio.sleep(STATE_POLL_S)

    watcher = asyncio.create_task(watch())
    try:
        while line := await read_line():
            try:
                cmd = json.loads(line).get("cmd")
            except (ValueError, AttributeError):
                log.warning("screen process: ignored a bad command")
                continue
            if cmd == "start":
                pub.start()
            elif cmd == "stop":
                pub.stop()
            elif cmd == "restart":
                pub.restart()
            elif cmd == "reload_keys":
                reload_keys = getattr(pub, "reload_keys", None)
                if reload_keys:
                    reload_keys()
            report()
    finally:
        watcher.cancel()
        pub._viewers = 0
        task = pub._task
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


def _emitter(out: TextIO) -> Callable[[dict], None]:
    def emit(obj: dict) -> None:
        try:
            out.write(json.dumps(obj) + "\n")
            out.flush()
        except (OSError, ValueError):  # the agent is gone; stdin EOF ends us next
            pass
    return emit


async def _main(out: TextIO) -> None:
    from ..config import Settings, device_token
    from ..connection.secure import SecureLink
    from ..osinfo import IS_WINDOWS
    from .screen import ScreenPublisher

    if IS_WINDOWS:
        from .. import win

        win.trust_bundled_certs()
        win.dpi_aware()  # capture and pointer positions in real pixels
    settings, token = Settings.load(), device_token()
    if not token:
        raise SystemExit("screen process: not paired")

    async def no_send(*_a, **_k) -> None:  # only used for the phones' keys, never sends
        return None

    link = SecureLink(settings, no_send)
    emit = _emitter(out)
    pub = ScreenPublisher(settings.server_url, token, settings.stream_fps, settings.stream_max_width,
                          settings.remote_control, audio=settings.stream_audio, phone_keys=link.keys_for,
                          on_media_key=lambda key: emit({"ev": "media_key", "key": key}),
                          on_denied=lambda phone, app: emit({"ev": "denied", "phone": phone, "app": app}))
    pub.reload_keys = link.reload  # a guest came or went (see guests.py)
    stdin = sys.stdin
    await serve(pub, lambda: asyncio.to_thread(stdin.readline), emit)


def main() -> None:
    faulthandler.enable()  # a native crash prints where it happened before the process dies
    out, sys.stdout = sys.stdout, sys.stderr  # stdout carries the protocol only; stray prints go to the log
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # libwebrtc logs hundreds of harmless warnings per minute (codec lists, ICE pings on unused network
    # adapters); keep its errors only, so our own stream stats stay readable in the agent log.
    logging.getLogger("livekit").setLevel(logging.ERROR)
    with contextlib.suppress(KeyboardInterrupt):  # Ctrl+C in the console reaches us too
        asyncio.run(_main(out))


if __name__ == "__main__":
    main()
