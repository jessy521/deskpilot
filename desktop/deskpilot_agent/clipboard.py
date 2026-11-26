"""Clipboard sync between the phone and this computer (text only).

* phone → computer: `clipboard.set {text, paste?}` puts the phone's text on this clipboard and, with `paste`,
  presses ⌘V / Ctrl+V right away. (Phones only read their clipboard when the user taps: iOS shows a notice
  every time an app reads it.)
* computer → phone: `clipboard.get` answers with this clipboard's text, which goes on the phone's clipboard.

Both happen only when the user asks on the phone. Everything travels over the phones' end-to-end encrypted
channel.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable

from .osinfo import IS_MAC, IS_WINDOWS

log = logging.getLogger(__name__)

MAX_CHARS = 100_000


def available() -> bool:
    return IS_MAC or IS_WINDOWS


def read() -> str | None:
    """The clipboard's text, or None if it holds no text."""
    if IS_MAC:
        from AppKit import NSPasteboard, NSPasteboardTypeString

        s = NSPasteboard.generalPasteboard().stringForType_(NSPasteboardTypeString)
        return str(s) if s is not None else None
    if IS_WINDOWS:
        from . import win

        s = win.clipboard_text()
        return s.replace("\r\n", "\n") if s is not None else None  # Windows line breaks; phones use \n
    return None


def write(text: str) -> bool:
    if IS_MAC:
        from AppKit import NSPasteboard, NSPasteboardTypeString

        pb = NSPasteboard.generalPasteboard()
        pb.clearContents()
        return bool(pb.setString_forType_(text, NSPasteboardTypeString))
    if IS_WINDOWS:
        from . import win

        return win.set_clipboard_text(text)
    return False


def press_paste() -> bool:
    """Press ⌘V (Mac) / Ctrl+V (Windows) in the app in front. False if the keypress can't be sent (Mac:
    Lapwing isn't allowed under Accessibility)."""
    if IS_MAC:
        from .stream.control import KEYCODES, QuartzBackend

        keys = QuartzBackend()
        if not keys.trusted():
            return False
        keys.key(KEYCODES["v"], ["cmd"])
        return True
    if IS_WINDOWS:
        from . import win

        return win.press("v", ["ctrl"])
    return False


Send = Callable[..., Awaitable[None]]


class ClipboardSync:
    """Handles the clipboard messages from phones."""

    def __init__(self, send: Send, enabled: bool = True):
        self._send = send
        self.enabled = enabled and available()

    async def handle(self, type_: str, payload: dict, sid: str | None, phone: str) -> None:
        to = [phone]
        if not self.enabled:
            await self._send("clipboard.status", {"ok": False, "error": "Clipboard sync is turned off on this "
                                                  "computer (clipboard_sync in ~/.deskpilot/config.yaml)."}, sid, to=to)
            return
        match type_:
            case "clipboard.set":
                await self._set(str(payload.get("text") or ""), bool(payload.get("paste")), sid, to)
            case "clipboard.get":
                text = await asyncio.to_thread(read)
                if not text:
                    await self._send("clipboard.status", {"ok": False, "error": "The computer's clipboard has no "
                                                          "text."}, sid, to=to)
                else:
                    await self._send("clipboard.text", {"text": text[:MAX_CHARS], "reason": "requested",
                                                        "cut": len(text) > MAX_CHARS}, sid, to=to)

    async def _set(self, text: str, paste: bool, sid: str | None, to: list[str]) -> None:
        if not text:
            await self._send("clipboard.status", {"ok": False, "error": "Nothing to send: your phone's "
                                                  "clipboard has no text."}, sid, to=to)
            return
        text = text[:MAX_CHARS]
        ok = await asyncio.to_thread(write, text)
        pasted = ok and paste and await asyncio.to_thread(press_paste)
        log.info("clipboard: %d characters from the phone%s", len(text), " (pasted)" if pasted else "")
        status = {"ok": ok, "action": "paste" if paste else "set", "chars": len(text), "pasted": pasted}
        if not ok:
            status["error"] = "Couldn't use the computer's clipboard (another app may be holding it)."
        elif paste and not pasted:
            status["error"] = ("Copied, but couldn't press paste: allow Lapwing under Privacy & Security → "
                               "Accessibility on the Mac." if IS_MAC else "Copied, but couldn't press Ctrl+V.")
        await self._send("clipboard.status", status, None, to=to)
