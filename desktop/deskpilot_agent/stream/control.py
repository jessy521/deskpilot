"""Take-over mode: turn phone input events into real mouse/keyboard events (macOS and Windows).

Events arrive as JSON over the LiveKit data channel (topic "input"), only from phone
participants in this device's room. Coordinates are normalized (0..1) to the streamed
display, so they don't depend on the phone's screen size or zoom.

  {"t":"ctl","on":true}                          enter/leave control mode
  {"t":"move","x":.5,"y":.5}                     move pointer (lossy)
  {"t":"click","x":.5,"y":.5,"b":"left","n":1}   one click; b=left|right, n=click state (2 = 2nd of a double-click)
  {"t":"down"|"up","x":..,"y":..}                left button down/up (drag)
  {"t":"scroll","dx":0,"dy":-40}                 scroll by pixels
  {"t":"text","s":"hello"}                       type unicode text
  {"t":"key","k":"enter","mods":["cmd"]}         special key or shortcut

macOS needs Accessibility permission for the app running the agent (Lapwing.app);
without it, posted events are silently dropped. Windows needs no permission, but it won't let a normal
app control windows that run as administrator (UAC prompts, admin tools).
"""
from __future__ import annotations

import json
import logging
import platform
import time
from collections.abc import Callable
from dataclasses import dataclass

log = logging.getLogger(__name__)

# ANSI virtual key codes (Carbon/HIToolbox Events.h)
KEYCODES: dict[str, int] = {
    "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9, "b": 11, "q": 12,
    "w": 13, "e": 14, "r": 15, "y": 16, "t": 17, "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23,
    "=": 24, "9": 25, "7": 26, "-": 27, "8": 28, "0": 29, "]": 30, "o": 31, "u": 32, "[": 33, "i": 34,
    "p": 35, "l": 37, "j": 38, "'": 39, "k": 40, ";": 41, "\\": 42, ",": 43, "/": 44, "n": 45, "m": 46,
    ".": 47, "`": 50,
    "enter": 36, "tab": 48, "space": 49, "backspace": 51, "escape": 53, "delete": 117,
    "home": 115, "end": 119, "pageup": 116, "pagedown": 121,
    "left": 123, "right": 124, "down": 125, "up": 126,
    # function keys (a browser's keyboard has them; the phone's doesn't)
    "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97, "f7": 98, "f8": 100, "f9": 101,
    "f10": 109, "f11": 103, "f12": 111,
}
MOD_FLAGS = {"cmd": 1 << 20, "shift": 1 << 17, "alt": 1 << 19, "ctrl": 1 << 18}  # kCGEventFlagMask*


@dataclass
class Display:
    left: float
    top: float
    width: float
    height: float

    def to_point(self, x: float, y: float) -> tuple[float, float]:
        """Normalized (0..1) → global display coordinates in points, clamped to the display."""
        x = min(max(float(x), 0.0), 1.0)
        y = min(max(float(y), 0.0), 1.0)
        return self.left + x * (self.width - 1), self.top + y * (self.height - 1)


class RemoteControl:
    """Parses input events and drives a backend (Quartz on macOS; injectable for tests)."""

    def __init__(self, display: Display, enabled: bool = True, backend: InputBackend | None = None,
                 on_state: Callable[[dict], None] | None = None,
                 guard: Callable[[str | None, tuple[float, float] | None], str | None] | None = None,
                 on_blocked: Callable[[str | None, str], None] | None = None):
        """guard(phone, point): the app's name if that phone may not click there (point) or type (None:
        into the front app), else None. See policy.input_blocked."""
        self.display = display
        self.guard = guard
        self.on_blocked = on_blocked or (lambda _phone, _app: None)  # counted toward pausing the phone
        self.phone: str | None = None  # who sent the event being handled
        self._drop_drag = False  # a drag that started on a blocked app: its moves and release are dropped
        self._blocked_log: dict[str, float] = {}
        self.enabled = enabled
        self.backend = backend or default_backend()
        self.on_state = on_state or (lambda _s: None)
        self.active = False
        self.extra: dict = {}
        self._down = False
        self._last: tuple[float, float] = (0.0, 0.0)

    def state(self) -> dict:
        # extra: set by the screen stream, e.g. {"locked": True, "unlock": True} while the phone sees the
        # Windows lock screen through the unlock helper (the phone then seals input with its unlock key)
        return {"t": "ctl_state", "on": self.active, "allowed": self.enabled,
                "trusted": self.backend.trusted(), "w": self.display.width, "h": self.display.height, **self.extra}

    def stop(self) -> None:
        if self._down:
            self.backend.button(self._last, "left", down=False)
            self._down = False
        if self.active:
            self.active = False
            log.info("remote control: off")

    def handle(self, raw: bytes | str, phone: str | None = None) -> None:
        self.phone = phone
        try:
            ev = json.loads(raw)
            t = ev.get("t")
        except (ValueError, AttributeError):
            return
        if t == "ctl":
            if ev.get("on") and self.enabled:
                if not self.active:
                    self.active = True
                    log.info("remote control: on")
                    self.backend.request_trust()
            else:
                self.stop()
            self.on_state(self.state())
            return
        if t == "hello":
            self.on_state(self.state())
            return
        if not self.active:
            return
        try:
            self._dispatch(t, ev)
        except (KeyError, TypeError, ValueError) as e:
            log.debug("bad input event %s: %s", ev, e)

    def _blocked(self, point: tuple[float, float] | None) -> bool:
        """Whether the permission rules keep this input from the app it would reach (logged, not too often)."""
        if self.guard is None:
            return False
        try:
            app = self.guard(self.phone, point)
        except Exception:
            log.exception("remote control: permission check failed; input dropped")
            return True
        if app is None:
            return False
        now = time.monotonic()
        if now - self._blocked_log.get(app, 0.0) > 5:
            self._blocked_log[app] = now
            log.info("remote control: input to %s blocked by the phone's permission rules", app)
            from ..approvals import audit

            audit({"policy": "denied", "phone": self.phone, "app": app, "need": "write", "via": "take-over"})
            self.on_blocked(self.phone, app)
        return True

    def _dispatch(self, t: str, ev: dict) -> None:
        if t in ("move", "click", "down", "up"):
            p = self.display.to_point(ev["x"], ev["y"])
            self._last = p
        match t:
            case "move":
                self.backend.move(p, dragging=self._down)
            case "click":
                if self._blocked(p):
                    return
                self.backend.click(p, "right" if ev.get("b") == "right" else "left", 2 if ev.get("n") == 2 else 1)
            case "down":
                if self._blocked(p):
                    self._drop_drag = True
                    return
                self._down = True
                self.backend.button(p, "left", down=True)
            case "up":
                if self._drop_drag:
                    self._drop_drag = False
                    return
                self._down = False
                self.backend.button(p, "left", down=False)
            case "scroll":
                if self._blocked(self._last):
                    return
                self.backend.scroll(int(ev.get("dx", 0)), int(ev.get("dy", 0)))
            case "text":
                s = str(ev.get("s", ""))[:500]
                if s and not self._blocked(None):
                    self.backend.text(s)
            case "key":
                if self._blocked(None):
                    return
                k = str(ev.get("k", "")).lower()
                mods = [m for m in ev.get("mods", []) if m in MOD_FLAGS]
                if k in KEYCODES:
                    self.backend.key(KEYCODES[k], mods)


class InputBackend:
    def trusted(self) -> bool: return True
    def request_trust(self) -> None: pass
    def move(self, p, dragging: bool) -> None: pass
    def click(self, p, button: str, count: int) -> None: pass
    def button(self, p, button: str, down: bool) -> None: pass
    def scroll(self, dx: int, dy: int) -> None: pass
    def text(self, s: str) -> None: pass
    def key(self, code: int, mods: list[str]) -> None: pass


class QuartzBackend(InputBackend):
    def __init__(self):
        import ApplicationServices as AS
        import Quartz as Q
        self.AS, self.Q = AS, Q

    def trusted(self) -> bool:
        return bool(self.AS.AXIsProcessTrusted())

    def request_trust(self) -> None:
        # Shows the macOS "allow Lapwing to control this computer" prompt once if not yet granted
        if not self.trusted():
            self.AS.AXIsProcessTrustedWithOptions({self.AS.kAXTrustedCheckOptionPrompt: True})

    def _post(self, ev) -> None:
        self.Q.CGEventPost(self.Q.kCGHIDEventTap, ev)

    def _mouse(self, kind, p, button) -> object:
        return self.Q.CGEventCreateMouseEvent(None, kind, p, button)

    def move(self, p, dragging: bool) -> None:
        Q = self.Q
        self._post(self._mouse(Q.kCGEventLeftMouseDragged if dragging else Q.kCGEventMouseMoved,
                               p, Q.kCGMouseButtonLeft))

    def click(self, p, button: str, count: int) -> None:
        Q = self.Q
        if button == "right":
            down, up, btn = Q.kCGEventRightMouseDown, Q.kCGEventRightMouseUp, Q.kCGMouseButtonRight
        else:
            down, up, btn = Q.kCGEventLeftMouseDown, Q.kCGEventLeftMouseUp, Q.kCGMouseButtonLeft
        self._post(self._mouse(Q.kCGEventMouseMoved, p, Q.kCGMouseButtonLeft))
        # One press; `count` is its click state. The phone sends n=1 then n=2 for a double-click,
        # exactly like a real mouse, so apps see a proper double-click.
        for kind in (down, up):
            ev = self._mouse(kind, p, btn)
            Q.CGEventSetIntegerValueField(ev, Q.kCGMouseEventClickState, count)
            self._post(ev)

    def button(self, p, button: str, down: bool) -> None:
        Q = self.Q
        self._post(self._mouse(Q.kCGEventLeftMouseDown if down else Q.kCGEventLeftMouseUp, p, Q.kCGMouseButtonLeft))

    def scroll(self, dx: int, dy: int) -> None:
        Q = self.Q
        self._post(Q.CGEventCreateScrollWheelEvent(None, Q.kCGScrollEventUnitPixel, 2, dy, dx))

    def text(self, s: str) -> None:
        Q = self.Q
        for i in range(0, len(s), 16):  # CGEventKeyboardSetUnicodeString handles short chunks reliably
            chunk = s[i:i + 16]
            for down in (True, False):
                ev = Q.CGEventCreateKeyboardEvent(None, 0, down)
                Q.CGEventKeyboardSetUnicodeString(ev, len(chunk.encode("utf-16-le")) // 2, chunk)
                self._post(ev)

    def key(self, code: int, mods: list[str]) -> None:
        Q = self.Q
        flags = 0
        for m in mods:
            flags |= MOD_FLAGS[m]
        for down in (True, False):
            ev = Q.CGEventCreateKeyboardEvent(None, code, down)
            Q.CGEventSetFlags(ev, flags)
            self._post(ev)


KEYNAMES = {code: name for name, code in KEYCODES.items()}  # backends that work with names (Windows)


class WindowsBackend(InputBackend):
    """SendInput: the same path as a real mouse and keyboard. Events run in order on one worker thread,
    because typing is paced (see win.type_text) and mustn't hold up the live screen."""

    def __init__(self):
        from concurrent.futures import ThreadPoolExecutor

        from .. import win
        self.win = win
        self._q = ThreadPoolExecutor(1, thread_name_prefix="take-control")

    def _do(self, fn, *args) -> None:
        self._q.submit(fn, *args)

    def drain(self, timeout: float = 30) -> None:
        """Wait until every queued event has been sent (tests)."""
        self._q.submit(lambda: None).result(timeout)

    def move(self, p, dragging: bool) -> None:
        self._do(self.win.cursor_to, *p)

    def click(self, p, button: str, count: int) -> None:
        # The phone sends a double-click as two clicks (n=1, n=2); Windows times them into a double-click
        self._do(self.win.cursor_to, *p)
        self._do(self.win.click, button)

    def button(self, p, button: str, down: bool) -> None:
        self._do(self.win.cursor_to, *p)
        self._do(self.win.mouse_button, button, down)

    def scroll(self, dx: int, dy: int) -> None:
        self._do(self.win.scroll, dx, dy)

    def text(self, s: str) -> None:
        self._do(self.win.type_text, s)

    def key(self, code: int, mods: list[str]) -> None:
        name = KEYNAMES.get(code)
        if name:
            self._do(self.win.press, name, mods)


def default_backend() -> InputBackend:
    if platform.system() == "Windows":
        return WindowsBackend()
    if platform.system() == "Darwin":
        try:
            return QuartzBackend()
        except ImportError:
            log.warning("pyobjc Quartz not installed; remote control disabled")
    return InputBackend()
