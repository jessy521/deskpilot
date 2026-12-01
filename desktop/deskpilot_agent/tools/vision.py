"""Seeing the screen and clicking by position, for apps whose controls ui_snapshot can't read.

screen_look sends the model a screenshot so it can see what's on screen. screen_click takes a description
of what to click ("the red Subscribe button under the video"), finds it with a separate pointing request
to the vision model, clicks there with the same input backend as take-over mode, and sends back a fresh
screenshot so the model can see whether it worked before telling the user.

Why a separate request: asked for coordinates inside a tool call, Gemini 2.5 Flash guessed round numbers
50-200 units off (out of 1000). Asked to point (`{"point": [y, x]}`, the format it was trained on) with
thinking turned off, it lands on target in about 2 s; with thinking on it was slower (3.4 s) and less precise.
Positions are on a 0-1000 scale (x from left, y from top), independent of the screen's size.

Capture: on macOS the screenshot comes from `screencapture` (ScreenCaptureKit, ~0.15 s). The older
CGWindowListCreateImage path that mss uses hung for 30 s per call on macOS 26 after the agent and the live
screen captured at the same moment, and froze the live screen; it isn't used here on macOS.
"""
from __future__ import annotations

import asyncio
import base64
import logging
import os
import re
import subprocess
import tempfile
import time
from dataclasses import dataclass
from typing import Any

from ..config import Settings
from ..osinfo import IS_MAC
from .base import Risk, Tool, ToolResult

log = logging.getLogger(__name__)

MAX_WIDTH = 1600          # screenshots for the model: 1440 wide on a typical Mac (2880 retina pixels / 2)
GRID = 10                 # lines every 100 units on the 0-1000 scale
SETTLE_S = 0.8            # after a click, before the screenshot that shows the result
HOVER_S = 0.5             # after moving the mouse to reveal hover-only controls
NUDGE_S = 0.3             # after the small wiggle before a screenshot
POINT_PROMPT = ('Point to: {target}\nAnswer with JSON only: {{"point": [y, x], "label": "<visible text or name of '
                'the element at that point>"}} with y and x normalized to 0-1000 (y from the top, x from the left). '
                'If that exact element is not visible on screen, answer {{"point": null}}; never point at a '
                'different element instead.')


@dataclass
class Look:
    left: float
    top: float
    width: float
    height: float
    at: float


LAST: Look | None = None


def vision_available(settings: Settings) -> bool:
    from ..agent.llm import vision_providers

    return bool(vision_providers(settings))


def _main_display() -> tuple[float, float, float, float]:
    """Main display in global coordinates (points on macOS), without capturing anything."""
    if IS_MAC:
        import Quartz as Q

        b = Q.CGDisplayBounds(Q.CGMainDisplayID())
        return b.origin.x, b.origin.y, b.size.width, b.size.height
    import mss

    with mss.mss() as sct:
        mon = sct.monitors[1]
    return mon["left"], mon["top"], mon["width"], mon["height"]


def cursor_pos() -> tuple[float, float] | None:
    """Where the mouse pointer is, in the same global coordinates the input backends use."""
    try:
        if IS_MAC:
            import Quartz as Q

            p = Q.CGEventGetLocation(Q.CGEventCreate(None))
            return p.x, p.y
        import ctypes
        from ctypes import wintypes

        pt = wintypes.POINT()
        if ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):  # type: ignore[attr-defined]
            return float(pt.x), float(pt.y)
    except Exception:
        log.debug("couldn't read the pointer position", exc_info=True)
    return None


def nudge(b: Any) -> bool:
    """Wiggle the pointer a few points and back: video players and many web apps show their controls only
    after the mouse moves, and a screenshot taken without that misses them. True if it moved."""
    pos = cursor_pos()
    if pos is None or b is None:
        return False
    x, y = pos
    b.move((x + 3, y + 3), False)
    time.sleep(0.04)
    b.move((x, y), False)
    if hasattr(b, "drain"):
        b.drain()
    return True


def paste_code(text: str, b: Any) -> bool:
    """Multi-line or long text is pasted (see ui.paste_mac); False means type it instead."""
    if "\n" not in text and len(text) <= 120:
        return False
    if IS_MAC:
        from .ui import paste_mac

        return paste_mac(text, b)
    from .. import win

    if hasattr(b, "drain"):
        b.drain()
    return win.paste_text(text)


def _input_backend() -> Any:
    """The mouse/keyboard backend if this computer lets Lapwing use it, else None (no permission prompt)."""
    try:
        from ..stream.control import default_backend

        b = default_backend()
        return b if b.trusted() else None
    except Exception:
        return None


def _grab_mac(max_width: int) -> Any:
    import numpy as np
    from PIL import Image

    fd, path = tempfile.mkstemp(prefix="lapwing-look-", suffix=".jpg")
    os.close(fd)
    try:
        subprocess.run(["screencapture", "-x", "-t", "jpg", path], check=True, timeout=15,
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        with Image.open(path) as im:
            im.draft("RGB", (max_width, max_width))  # JPEG decodes straight to 1/2, 1/4… size: fast
            im = im.convert("RGB")
            if im.width > max_width:
                im = im.resize((max_width, round(im.height * max_width / im.width)))
            return np.asarray(im).copy()
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def _grab_mss(max_width: int) -> Any:
    import mss
    import numpy as np

    with mss.mss() as sct:
        shot = sct.grab(sct.monitors[1])
    raw = np.frombuffer(shot.bgra, dtype=np.uint8).reshape(shot.height, shot.width, 4)
    step = max(1, -(-shot.width // max_width))  # ceil: keep the width at or under max_width
    return np.ascontiguousarray(raw[::step, ::step, [2, 1, 0]])


def grab(max_width: int = MAX_WIDTH) -> tuple[Any, Look]:
    """RGB array of the main display (at most max_width wide) and where that display is."""
    from .appcheck import hide

    img = _grab_mac(max_width) if IS_MAC else _grab_mss(max_width)
    look = Look(*_main_display(), time.time())
    return hide(img, (look.left, look.top, look.width, look.height)), look  # apps hidden from this phone


def encode(img: Any) -> bytes:
    """JPEG (smaller to upload, so faster) when Pillow is there, else PNG."""
    try:
        import io

        from PIL import Image

        buf = io.BytesIO()
        Image.fromarray(img).save(buf, "JPEG", quality=85)
        return buf.getvalue()
    except ImportError:
        import mss.tools

        h, w = img.shape[:2]
        return mss.tools.to_png(img.tobytes(), (w, h))


def data_url(image: bytes) -> str:
    mime = "image/jpeg" if image[:2] == b"\xff\xd8" else "image/png"
    return f"data:{mime};base64," + base64.b64encode(image).decode()


def capture(grid: bool = False) -> tuple[bytes, Look, tuple[int, int]]:
    """Encoded screenshot of the main display (optional grid) and where that display is."""
    img, look = grab()
    if grid:
        img = img.copy()
        draw_grid(img)
    return encode(img), look, (img.shape[1], img.shape[0])


def pointing_provider(settings: Settings) -> Any:
    """Which model finds click targets: a non-Claude one (Gemini) when it has a key, since its pointing was
    measured accurate and fast with thinking off; otherwise Claude (whose thinking can't be switched off)."""
    from ..agent.llm import is_claude, vision_providers

    providers = vision_providers(settings)
    return next((p for p in providers if not is_claude(p.model)), None) or (providers[0] if providers else None)


async def ask_point(settings: Settings, image: bytes, target: str) -> tuple[float, float, str] | None:
    """One pointing request to a vision model: (x, y) on 0-1000 and what's there, or None if not visible."""
    import litellm

    from ..agent.llm import CLAUDE_PARAMS, is_claude
    from ..config import get_secret

    p = pointing_provider(settings)
    if p is None:
        return None
    kwargs: dict[str, Any] = {"model": p.model}
    if p.api_base:
        kwargs["api_base"] = p.api_base
    if p.needs_key:
        kwargs["api_key"] = get_secret(f"llm_key:{p.name}")
    if is_claude(p.model):
        kwargs.update({**CLAUDE_PARAMS, "reasoning_effort": "low"})  # effort first: see llm.CLAUDE_PARAMS
    else:
        kwargs.update(temperature=0, reasoning_effort="disable", drop_params=True)  # no thinking: faster, precise
    resp = await litellm.acompletion(messages=[{"role": "user", "content": [
        {"type": "image_url", "image_url": {"url": data_url(image)}},
        {"type": "text", "text": POINT_PROMPT.format(target=target[:300])}]}], **kwargs)
    return parse_point(resp.choices[0].message.content or "")


def parse_point(text: str) -> tuple[float, float, str] | None:
    m = re.search(r"\[\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*\]", text)
    if not m:
        return None
    y, x = float(m.group(1)), float(m.group(2))
    if not (0 <= x <= 1000 and 0 <= y <= 1000):
        return None
    label = re.search(r'"label"\s*:\s*"((?:[^"\\]|\\.)*)"', text)
    return x, y, (label.group(1)[:80] if label else "")


async def locate(settings: Settings, img: Any, target: str) -> tuple[float, float, str] | None:
    """Find target in a screenshot: (x, y) on 0-1000 and the label of what's there."""
    return await ask_point(settings, encode(img), target)


def draw_grid(img: Any) -> None:
    """Faint magenta lines every 100 units, blended so text under them stays readable."""
    h, w = img.shape[:2]
    for k in range(1, GRID):
        x, y = round(k * w / GRID), round(k * h / GRID)
        for line in (img[:, x], img[y, :]):
            line[...] = line // 3 * 2 + (85, 0, 85)


def to_point(look: Look, x: float, y: float) -> tuple[float, float]:
    from ..stream.control import Display

    return Display(look.left, look.top, look.width, look.height).to_point(x / 1000, y / 1000)


class ScreenLook(Tool):
    name = "screen_look"
    description = ("Look at the screen: you get a screenshot of the main display. Use it to see what's on screen, "
                   "or to find things to click in apps ui_snapshot can't read (games, video players, canvas or web "
                   "apps, custom controls). screen_click and screen_scroll already send a screenshot of their "
                   "result, so you don't need screen_look after them.")
    parameters = {"type": "object", "properties": {}}
    risk = "low"

    async def run(self, grid: bool = False, **_ignored: Any) -> ToolResult:
        global LAST
        if not vision_available(self.settings):
            return ToolResult(False, "No model that can see images is set up. Ask the user to add Gemini in "
                              "`lapwing setup` (free). Meanwhile use ui_snapshot or hand_over.", "no vision model")
        try:
            if await asyncio.to_thread(nudge, await asyncio.to_thread(_input_backend)):
                await asyncio.sleep(NUDGE_S)
            png, look, (w, h) = await asyncio.to_thread(capture, grid)
        except Exception as e:  # screen recording permission, no display, …
            return ToolResult(False, f"couldn't capture the screen: {e}. On macOS, Lapwing needs Screen "
                              "Recording permission (System Settings → Privacy & Security).", "capture failed")
        LAST = look
        return ToolResult(True, f"screenshot attached ({w}x{h})", "looked", image=png)


class _ScreenInput(Tool):
    risk = "medium"

    def approval_scope(self, args: dict) -> str | None:
        return None if self.risk_for(args) == "high" else "screen"

    async def _where(self, target: str, b: Any) -> tuple[Look | None, float, float, str, str]:
        """Find target on a fresh screenshot. If it isn't there, move the mouse over the middle of the screen
        (video players and many web apps hide controls until then) and look once more.
        Returns (look, x, y, label of what's there, error)."""
        global LAST
        if not target:
            return None, 0, 0, "", "say what to click in target"
        if not vision_available(self.settings):
            return None, 0, 0, "", "No model that can see images is set up (add Gemini in `lapwing setup`)."
        found = None
        try:
            for attempt in range(2):
                if attempt == 0 and await asyncio.to_thread(nudge, b):
                    await asyncio.sleep(NUDGE_S)
                if attempt:
                    look0 = Look(*(await asyncio.to_thread(_main_display)), time.time())
                    await asyncio.to_thread(b.move, to_point(look0, 500, 450), False)
                    await self._flush(b)
                    await asyncio.sleep(HOVER_S)
                img, look = await asyncio.to_thread(grab)
                found = await locate(self.settings, img, target)
                if found is not None:
                    break
        except Exception as e:
            return None, 0, 0, "", f"couldn't look for {target!r}: {type(e).__name__}: {e}"
        if found is None:
            return None, 0, 0, "", (
                f"couldn't find {target!r} on screen, even with the mouse moved over the middle of the screen. "
                "Don't guess: use a keyboard shortcut if there is one, scroll, describe it by its visible text, "
                "or tell the user what you see.")
        LAST = look
        return look, found[0], found[1], found[2], ""

    async def _after(self) -> bytes | None:
        """A screenshot of the result, sent with the tool result so the model checks before claiming success."""
        global LAST
        await asyncio.sleep(SETTLE_S)
        try:
            img, LAST = await asyncio.to_thread(grab)
            return encode(img)
        except Exception:
            log.debug("after-action screenshot failed", exc_info=True)
            return None

    @staticmethod
    async def _app_allows(p: tuple[float, float]) -> ToolResult | None:
        """Clicking, scrolling and typing need `write` on the app whose window is there."""
        from . import appcheck

        try:
            await asyncio.to_thread(appcheck.at, p[0], p[1], "write")
        except PermissionError as e:
            return ToolResult(False, str(e), "blocked by rules")
        return None

    @staticmethod
    def _backend():
        from ..stream.control import default_backend

        b = default_backend()
        if not b.trusted():
            b.request_trust()
            return None
        return b

    @staticmethod
    async def _flush(b) -> None:
        if hasattr(b, "drain"):  # Windows sends input on its own thread
            await asyncio.to_thread(b.drain)


def _no_input() -> ToolResult:
    return ToolResult(False, "This computer hasn't allowed Lapwing to control the mouse and keyboard (macOS: "
                      "System Settings → Privacy & Security → Accessibility, then reopen Lapwing). Offer hand_over.",
                      "no permission")


class ScreenClick(_ScreenInput):
    name = "screen_click"
    description = ("Click something on screen when ui_press can't reach it: describe it in target and the tool "
                   "finds it on a fresh screenshot and clicks it. Be specific: visible text or icon, color, and where "
                   "it is (e.g. 'the blue Play button under the album cover'). Optionally type text right after the "
                   "click (e.g. into a search box) "
                   "and press Return with submit. You get a screenshot of the result: check it before telling the "
                   "user it worked.")
    parameters = {"type": "object",
                  "properties": {"target": {"type": "string",
                                            "description": "what to click, described so it can be found"},
                                 "button": {"type": "string", "enum": ["left", "right"]},
                                 "double": {"type": "boolean"},
                                 "type_text": {"type": "string", "description": "text to type after clicking"},
                                 "submit": {"type": "boolean", "description": "press Return after typing"}},
                  "required": ["target"]}

    repeat_limit = 3  # clicking the same thing over and over means it isn't working

    def repeat_key(self, args: dict) -> str:
        return " ".join(str(args.get("target", "")).lower().split())

    def risk_for(self, args: dict) -> Risk:
        from .ui import DANGEROUS

        return "high" if DANGEROUS.search(str(args.get("target", ""))) else "medium"

    def approval_reason(self, args: dict) -> str:
        target = str(args.get("target", "something"))[:60]
        if self.risk_for(args) == "high":
            return f'Click "{target}" on the screen? This may send, delete or pay for something.'
        return f'Let Lapwing click on the screen for this task (first: "{target}")'

    async def run(self, target: str, button: str = "left", double: bool = False, type_text: str = "",
                  submit: bool = False, **_ignored: Any) -> ToolResult:
        from ..stream.control import KEYCODES

        b = await asyncio.to_thread(self._backend)
        if b is None:
            return _no_input()
        look, x, y, label, err = await self._where(target, b)
        if look is None:
            return ToolResult(False, err, "not found" if "find" in err else "can't click")
        p = to_point(look, x, y)
        if blocked := await self._app_allows(p):
            return blocked
        btn = "right" if button == "right" else "left"

        def act() -> None:
            b.click(p, btn, 1)
            if double:
                time.sleep(0.05)
                b.click(p, btn, 2)
            if type_text:
                time.sleep(0.3)
                if not paste_code(type_text[:20000], b):
                    b.text(type_text[:2000])
                if submit:
                    time.sleep(0.1)
                    b.key(KEYCODES["enter"], [])

        await asyncio.to_thread(act)
        await self._flush(b)
        after = await self._after()
        typed = f" and typed {len(type_text)} chars" if type_text else ""
        there = f' The element found there: "{label}".' if label else ""
        return ToolResult(True, f"Clicked at ({x:.0f}, {y:.0f}) for {target!r}{typed}.{there} The attached "
                          "screenshot shows the screen now: check that it did what you wanted before telling the "
                          "user. If a menu or a confirmation dialog opened, finish it; if the wrong thing was "
                          "clicked, go back (e.g. Escape) and try another way.",
                          f'click "{(label or target)[:40]}"', image=after)


class ScreenScroll(_ScreenInput):
    name = "screen_scroll"
    description = ("Scroll a list, page or panel to see more of it. target says what to scroll (e.g. 'the song "
                   "list'); without it the middle of the screen scrolls. amount is in screen heights (default 0.5).")
    parameters = {"type": "object",
                  "properties": {"direction": {"type": "string", "enum": ["up", "down", "left", "right"]},
                                 "target": {"type": "string"},
                                 "amount": {"type": "number"}},
                  "required": ["direction"]}

    def approval_reason(self, args: dict) -> str:
        return "Let Lapwing click and scroll on the screen for this task"

    async def run(self, direction: str, target: str = "", amount: float = 0.5, **_ignored: Any) -> ToolResult:
        b = await asyncio.to_thread(self._backend)
        if b is None:
            return _no_input()
        if target:
            look, x, y, _label, err = await self._where(target, b)
            if look is None:
                return ToolResult(False, err, "can't scroll")
        else:  # the middle of the screen
            look = Look(*(await asyncio.to_thread(_main_display)), time.time())
            x = y = 500.0
        p = to_point(look, x, y)
        if blocked := await self._app_allows(p):
            return blocked
        pixels = int(max(0.1, min(float(amount), 3.0)) * look.height)
        # pixel scroll deltas: positive dy scrolls content down toward the top (wheel "up")
        dx, dy = {"up": (0, pixels), "down": (0, -pixels), "left": (pixels, 0), "right": (-pixels, 0)}[
            direction if direction in ("up", "down", "left", "right") else "down"]

        def act() -> None:
            b.move(p, dragging=False)
            time.sleep(0.05)
            b.scroll(dx, dy)

        await asyncio.to_thread(act)
        await self._flush(b)
        after = await self._after()
        return ToolResult(True, f"scrolled {direction} at ({x:.0f}, {y:.0f}); the attached screenshot shows the "
                          "screen now.", f"scroll {direction}", image=after)
