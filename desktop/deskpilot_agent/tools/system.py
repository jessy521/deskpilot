"""Lock the Mac, wake its display, and report whether it's locked.

Unlocking is deliberately not automated: DeskPilot never stores the login password. To unlock remotely,
wake the screen and type the password yourself with the take-over keyboard (end-to-end encrypted).
"""
from __future__ import annotations

import asyncio
import platform
import subprocess
import time

from .base import Risk, Tool, ToolResult

IS_MAC = platform.system() == "Darwin"


def is_locked() -> bool | None:
    """True/False on macOS (the session dict only carries the flag while locked), None elsewhere."""
    if not IS_MAC:
        return None
    import Quartz

    d = Quartz.CGSessionCopyCurrentDictionary() or {}
    return bool(d.get("CGSSessionScreenIsLocked", False))


def display_asleep() -> bool | None:
    if not IS_MAC:
        return None
    import Quartz

    return bool(Quartz.CGDisplayIsAsleep(Quartz.CGMainDisplayID()))


def wake_display() -> None:
    # declares user activity for 2 s: turns the display on (doesn't unlock)
    subprocess.run(["caffeinate", "-u", "-t", "2"], timeout=10, check=False)


def lock_screen() -> bool:
    """Lock now with the system shortcut ⌃⌘Q; fall back to sleeping the display (locks when
    'require password after sleep' is immediate). Returns whether the Mac reports locked."""
    from ..stream.control import KEYCODES, QuartzBackend

    QuartzBackend().key(KEYCODES["q"], ["ctrl", "cmd"])
    for _ in range(10):
        time.sleep(0.2)
        if is_locked():
            return True
    subprocess.run(["pmset", "displaysleepnow"], timeout=10, check=False)
    time.sleep(1)
    return bool(is_locked())


def status_text() -> str:
    locked = is_locked()
    return "unknown" if locked is None else ("locked" if locked else "unlocked")


class ScreenLock(Tool):
    name = "screen_lock"
    description = ("Lock the Mac's screen ('lock'), turn its display on ('wake'), or check whether it's locked "
                   "('status'). Unlocking needs the user's password: never ask for it — tell the user to wake the "
                   "screen and type it themselves with Take control (offer hand_over).")
    parameters = {"type": "object",
                  "properties": {"action": {"type": "string", "enum": ["lock", "wake", "status"]}},
                  "required": ["action"]}
    risk = "low"

    def risk_for(self, args: dict) -> Risk:
        # locking is easy to do and hard to undo remotely (needs the password), so ask first
        return "medium" if args.get("action") == "lock" else "low"

    def approval_reason(self, args: dict) -> str | None:
        if args.get("action") == "lock":
            return "Lock your Mac? You'll need your password to unlock it."
        return None

    async def run(self, action: str) -> ToolResult:
        if not IS_MAC:
            return ToolResult(False, "only implemented for macOS", "unsupported")
        if action == "lock":
            ok = await asyncio.to_thread(lock_screen)
            msg = "the Mac is now locked" if ok else ("tried to lock, but the Mac doesn't report locked "
                                                      "(check Accessibility permission for DeskPilot)")
            return ToolResult(ok, msg, "locked" if ok else "lock failed")
        if action == "wake":
            await asyncio.to_thread(wake_display)
            return ToolResult(True, f"display woken; screen is {status_text()}", "screen woken")
        return ToolResult(True, f"screen is {status_text()}", status_text())
