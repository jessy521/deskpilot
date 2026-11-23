"""Lock the computer, wake its display, and report whether it's locked (macOS and Windows).

Unlocking is deliberately not automated: Lapwing never stores the login password. On a Mac you unlock
remotely by waking the screen and typing the password yourself with the take-over keyboard (end-to-end
encrypted). Windows runs its lock screen on a protected desktop that normal programs can't see or type
into, so there you unlock at the PC itself.
"""
from __future__ import annotations

import asyncio
import subprocess
import time

from .. import win
from ..osinfo import COMPUTER, IS_MAC, IS_WINDOWS
from .base import Risk, Tool, ToolResult


def is_locked() -> bool | None:
    """True/False on macOS (the session dict only carries the flag while locked) and Windows, else None."""
    if IS_WINDOWS:
        return win.is_locked()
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
    if IS_WINDOWS:
        win.wake_display()
        return
    # declares user activity for 2 s: turns the display on (doesn't unlock)
    subprocess.run(["caffeinate", "-u", "-t", "2"], timeout=10, check=False)


def lock_screen() -> bool:
    """Lock now with the system shortcut ⌃⌘Q; fall back to sleeping the display (locks when
    'require password after sleep' is immediate). Returns whether the Mac reports locked."""
    if IS_WINDOWS:
        if not win.lock():
            return False
        for _ in range(15):
            time.sleep(0.2)
            if win.is_locked():
                return True
        return bool(win.is_locked())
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
    description = (f"Lock the {COMPUTER}'s screen ('lock'), turn its display on ('wake'), or check whether it's locked "
                   "('status'). Unlocking needs the user's password: never ask for it — " + (
                       "Windows doesn't let any app see or type into its lock screen, so tell the user to unlock "
                       "it at the PC itself (Take control and the live screen work again once it's unlocked)."
                       if IS_WINDOWS else
                       "tell the user to wake the screen and type it themselves with Take control (offer hand_over)."))
    parameters = {"type": "object",
                  "properties": {"action": {"type": "string", "enum": ["lock", "wake", "status"]}},
                  "required": ["action"]}
    risk = "low"

    def risk_for(self, args: dict) -> Risk:
        # locking is easy to do and hard to undo remotely (needs the password), so ask first
        return "medium" if args.get("action") == "lock" else "low"

    def approval_reason(self, args: dict) -> str | None:
        if args.get("action") == "lock":
            return f"Lock your {COMPUTER}? You'll need your password to unlock it."
        return None

    async def run(self, action: str) -> ToolResult:
        if not (IS_MAC or IS_WINDOWS):
            return ToolResult(False, "only implemented for macOS and Windows", "unsupported")
        if action == "lock":
            ok = await asyncio.to_thread(lock_screen)
            hint = "(check Accessibility permission for Lapwing)" if IS_MAC else ""
            msg = (f"the {COMPUTER} is now locked" if ok
                   else f"tried to lock, but it doesn't report locked {hint}")
            return ToolResult(ok, msg, "locked" if ok else "lock failed")
        if action == "wake":
            await asyncio.to_thread(wake_display)
            note = (" (unlock it at the PC: Windows doesn't allow remote typing on the lock screen)"
                    if IS_WINDOWS and is_locked() else "")
            return ToolResult(True, f"display woken; screen is {status_text()}{note}", "screen woken")
        return ToolResult(True, f"screen is {status_text()}", status_text())


# ---------------- display brightness ----------------
# macOS's DisplayServices framework is what the brightness keys and Control Center use for the built-in
# display; it needs no extra permission. (External monitors usually don't support it.)

def _display_services():
    import ctypes

    ds = ctypes.CDLL("/System/Library/PrivateFrameworks/DisplayServices.framework/DisplayServices")
    ds.DisplayServicesGetBrightness.argtypes = [ctypes.c_uint32, ctypes.POINTER(ctypes.c_float)]
    ds.DisplayServicesGetBrightness.restype = ctypes.c_int
    ds.DisplayServicesSetBrightness.argtypes = [ctypes.c_uint32, ctypes.c_float]
    ds.DisplayServicesSetBrightness.restype = ctypes.c_int
    ds.DisplayServicesCanChangeBrightness.argtypes = [ctypes.c_uint32]
    ds.DisplayServicesCanChangeBrightness.restype = ctypes.c_bool
    return ds


def get_brightness() -> int | None:
    """0-100, or None if the main display doesn't support it."""
    if IS_WINDOWS:
        return win.get_brightness()
    import ctypes

    import Quartz

    ds, did, v = _display_services(), Quartz.CGMainDisplayID(), ctypes.c_float()
    if not ds.DisplayServicesCanChangeBrightness(did) or ds.DisplayServicesGetBrightness(did, ctypes.byref(v)) != 0:
        return None
    return round(v.value * 100)


def set_brightness(percent: int) -> int | None:
    if IS_WINDOWS:
        return win.set_brightness(percent)
    import Quartz

    ds, did = _display_services(), Quartz.CGMainDisplayID()
    if not ds.DisplayServicesCanChangeBrightness(did):
        return None
    ds.DisplayServicesSetBrightness(did, max(0.0, min(1.0, percent / 100)))
    return get_brightness()


class DisplayBrightness(Tool):
    name = "display_brightness"
    description = (f"Read or change the {COMPUTER}'s screen brightness: 'get'; 'set' to `level` 0-100; "
                   "'up' / 'down' by `step` (default 10). For the built-in display. (Volume is media → set_volume.)")
    parameters = {"type": "object",
                  "properties": {"action": {"type": "string", "enum": ["get", "set", "up", "down"]},
                                 "level": {"type": "integer"}, "step": {"type": "integer"}},
                  "required": ["action"]}
    risk = "low"

    async def run(self, action: str, level: int | None = None, step: int = 10) -> ToolResult:
        if not (IS_MAC or IS_WINDOWS):
            return ToolResult(False, "only implemented for macOS and Windows", "unsupported")
        now = await asyncio.to_thread(get_brightness)
        if now is None:
            return ToolResult(False, "this display's brightness can't be changed from software (likely an "
                              "external monitor); tell the user to use the monitor's buttons", "unsupported")
        if action == "get":
            return ToolResult(True, f"brightness is {now}%", f"brightness {now}%")
        target = {"set": level if level is not None else now, "up": now + abs(step), "down": now - abs(step)}[action]
        target = max(0, min(100, int(target)))
        new = await asyncio.to_thread(set_brightness, target)
        return ToolResult(new is not None, f"brightness {now}% → {new}%", f"brightness {new}%")
