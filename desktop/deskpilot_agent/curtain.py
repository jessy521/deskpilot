"""Privacy curtain: the computer's own monitor shows black while it is used from the phone, and its keyboard and
mouse are blocked. The phone (and the agent) still see and drive the real screen.

The curtain is drawn by a host:
  * macOS: the menu-bar app (desktop/macos/main.swift). It reads our "privacy curtain: on / off" log lines (as it
    does for guests), draws a black window that screen capture leaves out (`sharingType = .none`) and blocks
    hardware input with an event tap. It starts the agent with LAPWING_CURTAIN=1; run from a terminal, there is
    no host and the curtain is unavailable.
  * Windows: this process, with curtain_win.py.

It never simply disappears with the computer unlocked: whenever it ends for any reason except the owner switching
it off, the computer is locked first. Design: docs/superpowers/specs/2026-12-08-privacy-curtain-design.md
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from collections.abc import Awaitable, Callable
from typing import Protocol

from .config import HOME

log = logging.getLogger(__name__)

ESCAPE_FILE = HOME / "curtain.escape"  # the Mac app writes it after someone at the desk held Esc
SCREEN_GONE_S = 10.0  # the live screen off this long while the curtain is on → lock and lift
TICK_S = 1.0

Send = Callable[..., Awaitable[None]]

ENDED = {
    "escape": "Someone at the computer held Esc, so the curtain is off and the computer is locked.",
    "screen": "The live screen ended, so the curtain is off and the computer is locked.",
    "host": "Lapwing on the computer stopped, so the curtain is off and the computer is locked.",
    "taskmgr": "Task Manager was opened at the PC, so the curtain is off and the PC is locked.",
    "agent": "Lapwing on the computer is stopping, so the curtain is off and the computer is locked.",
}


class Host(Protocol):
    def unavailable(self) -> str | None: ...   # why it can't be shown here (None: it can)
    def show(self) -> None: ...
    def hide(self) -> None: ...
    def poll(self) -> str | None: ...          # a reason from ENDED when the host ended it (or must), else None


class MacHost:
    """The menu-bar app draws the curtain; we only tell it, and notice when it is gone."""

    def __init__(self) -> None:
        self.parent = os.getppid()

    def unavailable(self) -> str | None:
        if os.environ.get("LAPWING_CURTAIN") != "1":
            return "The curtain needs the Lapwing menu bar app (the agent was started some other way)."
        return None

    def show(self) -> None:
        ESCAPE_FILE.unlink(missing_ok=True)
        log.info("privacy curtain: on")

    def hide(self) -> None:
        log.info("privacy curtain: off")

    def poll(self) -> str | None:
        if ESCAPE_FILE.exists():  # the app already locked the Mac and lifted the curtain
            ESCAPE_FILE.unlink(missing_ok=True)
            return "escape"
        if os.getppid() != self.parent:  # the app died (force quit): its windows went with it
            return "host"
        return None


def default_host() -> Host | None:
    from .osinfo import IS_MAC, IS_WINDOWS

    if IS_MAC:
        return MacHost()
    if IS_WINDOWS:
        from .curtain_win import WinHost

        return WinHost()
    return None


def _lock() -> bool:
    from .tools import system

    return system.lock_screen()


class Curtain:
    def __init__(self, send: Send, screen_running: Callable[[], bool], host: Host | None,
                 lock: Callable[[], bool] = _lock, clock: Callable[[], float] = time.monotonic):
        self._send = send  # SecureLink.send: (type, payload, session, to=...)
        self._screen_running = screen_running
        self.host = host
        self._lock = lock
        self._clock = clock
        self.on = False
        self.by: str | None = None  # the client that switched it on
        self._screen_gone_since: float | None = None

    def state(self, message: str | None = None) -> dict:
        s: dict = {"on": self.on, "available": self.unavailable() is None}
        if message:
            s["message"] = message
        return s

    def unavailable(self) -> str | None:
        if self.host is None:
            return "The privacy curtain isn't available on this computer."
        return self.host.unavailable()

    async def request(self, on: bool, phone: str | None, sid: str | None, *, allowed: bool) -> None:
        """`curtain.set` from a client. `allowed`: the client has full access (guests never get here)."""
        refuse = None
        if not allowed:
            refuse = "Only a phone with full access to this computer can use the privacy curtain."
        elif on and (why := self.unavailable()):
            refuse = why
        elif on and not self._screen_running():
            refuse = "Open the live screen first: the curtain stays on only while you're watching."
        if refuse:
            await self._send("curtain.state", self.state(refuse), sid, to=[phone] if phone else None)
            return
        if on and not self.on:
            await asyncio.to_thread(self.host.show)  # type: ignore[union-attr]
            self.on, self.by, self._screen_gone_since = True, phone, None
            _audit("on", phone)
            await self._send("curtain.state", self.state(), None)
        elif not on and self.on:
            await self.lift(None)  # the owner's choice: no lock
        else:
            await self._send("curtain.state", self.state(), sid, to=[phone] if phone else None)

    async def lift(self, reason: str | None) -> None:
        """End the curtain. With a reason (anything but the owner switching it off), lock the computer first."""
        if not self.on:
            return
        if reason and reason != "escape":  # after Esc the host has already locked
            try:
                locked = await asyncio.to_thread(self._lock)
                log.info("privacy curtain: computer locked before lifting (%s)", "ok" if locked else "not confirmed")
            except Exception:
                log.exception("privacy curtain: couldn't lock the computer")
        if reason not in ("escape", "host"):  # the host already took it down
            try:
                await asyncio.to_thread(self.host.hide)  # type: ignore[union-attr]
            except Exception:
                log.exception("privacy curtain: couldn't take it down")
        elif reason == "escape":
            log.info("privacy curtain: off (Esc at the computer)")
        self.on, self.by, self._screen_gone_since = False, None, None
        _audit("off", None, reason or "switched off")
        await self._send("curtain.state", self.state(ENDED.get(reason or "")), None)

    async def tick(self) -> None:
        if not self.on or self.host is None:
            return
        reason = self.host.poll()
        if reason is None:
            if self._screen_running():
                self._screen_gone_since = None
            elif self._screen_gone_since is None:
                self._screen_gone_since = self._clock()
            elif self._clock() - self._screen_gone_since >= SCREEN_GONE_S:
                reason = "screen"
        if reason:
            log.info("privacy curtain: ending (%s)", reason)
            await self.lift(reason)

    async def watch(self) -> None:
        while True:
            await asyncio.sleep(TICK_S)
            try:
                await self.tick()
            except Exception:
                log.exception("privacy curtain: check failed")


def _audit(state: str, phone: str | None, reason: str | None = None) -> None:
    from .approvals import audit

    entry = {"tool": "privacy.curtain", "args": {"on": state == "on"}, "approved": True, "ok": True,
             "summary": state + (f" ({reason})" if reason else "")}
    if phone:
        entry["phone"] = phone
    try:
        audit(entry)
    except OSError:
        log.exception("privacy curtain: couldn't write the audit log")
