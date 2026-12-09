"""Run the live screen in its own process (stream/worker.py), so a crash there can't take chat down.

Same interface the runtime used with ScreenPublisher: start(), stop(), restart(), `running`, `media_key`.
The process starts with the first viewer and then stays up (so opening the screen again is quick). If it
crashes while someone is watching, it's started again and the viewers get a new video key; after
MAX_CRASHES within CRASH_WINDOW_S it gives up until the next time a phone opens the screen.
"""
from __future__ import annotations

import asyncio
import json
import logging
import sys
import time
from collections import deque
from collections.abc import Callable

log = logging.getLogger(__name__)

MAX_CRASHES = 3
CRASH_WINDOW_S = 60.0
RESTART_DELAY_S = 1.0
# exit codes that mean "stopped", not "crashed": Ctrl+C on Windows (STATUS_CONTROL_C_EXIT), SIGINT/SIGTERM
_STOPPED = {0, 0xC000013A, -2, -15, 130}


def worker_argv() -> list[str]:
    if getattr(sys, "frozen", False):  # installed app: lapwing-cli.exe has the worker built in
        return [sys.executable, "screen-worker"]
    return [sys.executable, "-m", "deskpilot_agent.stream.worker"]


def describe_exit(code: int) -> str:
    if code < 0:
        return f"signal {-code}"
    return f"exit code {code} (0x{code & 0xFFFFFFFF:08X})" if code > 255 else f"exit code {code}"


class ScreenProcess:
    def __init__(self, on_media_key: Callable[[str], None], on_failed: Callable[[str], None] = lambda _m: None,
                 argv: list[str] | None = None, on_denied: Callable[[str, str], None] = lambda _p, _a: None):
        self.on_media_key = on_media_key
        self.on_denied = on_denied  # the phone's rules refused take-over input (see policy.note_denial)
        self.on_failed = on_failed  # gave up restarting: tell the phones
        self.argv = argv or worker_argv()
        # mirrored from the worker's state events
        self.running = False
        self.viewers = 0
        self.media_key: str | None = None
        self._proc: asyncio.subprocess.Process | None = None
        self._out: asyncio.Queue[dict] = asyncio.Queue()
        self._pump_task: asyncio.Task | None = None
        self._watch_task: asyncio.Task | None = None
        self._crashes: deque[float] = deque()
        self._closing = False

    # ---- the runtime's interface (sync, like ScreenPublisher) ----
    def start(self) -> None:
        self.viewers += 1  # optimistic; corrected by the worker's next state event
        self._send({"cmd": "start"})

    def stop(self) -> None:
        self.viewers = max(0, self.viewers - 1)
        self._send({"cmd": "stop"})  # queued after any pending start; dropped if no process is running

    def restart(self) -> None:
        self._send({"cmd": "restart"})

    def reload_keys(self) -> None:
        """Paired clients changed (a guest came or went): the screen process re-reads their keys."""
        self._send({"cmd": "reload_keys"})

    async def close(self) -> None:
        self._closing = True
        if self._pump_task:
            self._pump_task.cancel()
        proc = self._proc
        if proc is None or proc.returncode is not None:
            return
        if proc.stdin:
            proc.stdin.close()  # end of stdin: the worker stops the stream and exits
        try:
            await asyncio.wait_for(proc.wait(), 5)
        except TimeoutError:
            proc.kill()

    # ---- internals ----
    def _send(self, cmd: dict) -> None:
        self._out.put_nowait(cmd)
        if self._pump_task is None or self._pump_task.done():
            self._pump_task = asyncio.create_task(self._pump())

    async def _pump(self) -> None:
        """Deliver commands in order, starting the worker first if it isn't running."""
        while True:
            cmd = await self._out.get()
            if self._closing:
                return
            if self._proc is None:
                if cmd["cmd"] != "start":
                    continue  # nothing to stop or restart
                await self._spawn()
            proc = self._proc
            if proc is None or proc.stdin is None:
                continue
            try:
                proc.stdin.write((json.dumps(cmd) + "\n").encode())
                await proc.stdin.drain()
            except (ConnectionError, OSError):
                pass  # it just died; _watch handles that

    async def _spawn(self) -> None:
        log.info("screen stream: starting the screen process")
        self._proc = await asyncio.create_subprocess_exec(
            *self.argv, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)  # stderr: our console/log
        self._watch_task = asyncio.create_task(self._watch(self._proc))

    async def _watch(self, proc: asyncio.subprocess.Process) -> None:
        assert proc.stdout is not None
        while line := await proc.stdout.readline():
            try:
                ev = json.loads(line)
            except ValueError:
                log.debug("screen process: %s", line.decode(errors="replace").rstrip())
                continue
            if ev.get("ev") == "media_key" and ev.get("key"):
                self.media_key = ev["key"]
                self.on_media_key(ev["key"])
            elif ev.get("ev") == "denied" and ev.get("phone"):
                self.on_denied(str(ev["phone"]), str(ev.get("app") or ""))
            elif ev.get("ev") == "state":
                self.running, self.viewers = bool(ev.get("running")), int(ev.get("viewers") or 0)
                self.media_key = ev.get("media_key")
        code = await proc.wait()
        if self._proc is proc:
            self._proc = None
        watching = self.viewers
        self.running, self.media_key = False, None
        if self._closing or code in _STOPPED:
            self.viewers = 0
            return
        log.warning("screen stream: the screen process crashed (%s); chat keeps working", describe_exit(code))
        now = time.monotonic()
        self._crashes.append(now)
        while self._crashes and now - self._crashes[0] > CRASH_WINDOW_S:
            self._crashes.popleft()
        if not watching:
            self.viewers = 0
            return
        if len(self._crashes) >= MAX_CRASHES:
            self.viewers = 0
            self._crashes.clear()
            log.warning("screen stream: crashed %d times in a row; not restarting until the screen is opened "
                        "again", MAX_CRASHES)
            self.on_failed("The live screen keeps crashing on the PC, so it's off for now. Chat still works. "
                           "Close and reopen the screen to try again.")
            return
        log.info("screen stream: restarting it for %d viewer(s)", watching)
        await asyncio.sleep(RESTART_DELAY_S)
        if self._closing:
            return
        self.viewers = 0
        for _ in range(watching):
            self.start()  # the new process makes a new video key and sends it to the phones
