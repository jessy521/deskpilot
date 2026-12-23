"""Layer 3: work inside apps through the accessibility tree (no screenshots, no pixel guessing).

macOS uses the Accessibility API (below); Windows uses UI Automation (tools/ui_win.py). Both produce the
same Items (roles use the macOS names, e.g. AXButton, on both), so the tools and their safety rules are
shared.

ui_snapshot lists the front window's controls with short ids (e1, e2, …) and their labels;
ui_press / ui_type / ui_key act on them. Ids are only valid until the next snapshot, because
the window changes as you act — so the agent snapshots again after each step to check.

Needs the Accessibility permission for Lapwing (same one take-over mode uses).
Electron/Chromium apps (Spotify, Slack, VS Code, Chrome) hide their tree until an assistive
app asks for it, so we set AXManualAccessibility / AXEnhancedUserInterface on them first.
"""
from __future__ import annotations

import asyncio
import re
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ..osinfo import IS_WINDOWS
from . import discovery
from .base import Risk, Tool, ToolResult

# Buttons whose effect is hard to undo or leaves the machine: always ask, even mid-task.
DANGEROUS = re.compile(
    r"\b(send|delete|remove|erase|trash|buy|pay|purchase|order|checkout|check out|post|publish|tweet|share|"
    r"submit|transfer|withdraw|confirm|sign out|log ?out|uninstall|format|reset|discard|overwrite|"
    r"subscribe|unsubscribe|book|donate|approve|accept)\b", re.I)

ACTIONABLE_ROLES = {
    "AXButton", "AXCheckBox", "AXRadioButton", "AXPopUpButton", "AXMenuButton", "AXTextField", "AXTextArea",
    "AXComboBox", "AXLink", "AXMenuItem", "AXTab", "AXSlider", "AXDisclosureTriangle", "AXSearchField",
    "AXIncrementor", "AXSwitch", "AXToggle", "AXCell", "AXRow",
}
TEXT_ROLES = {"AXTextField", "AXTextArea", "AXComboBox", "AXSearchField"}
SHORT_ROLE = {
    "AXButton": "button", "AXCheckBox": "checkbox", "AXRadioButton": "radio", "AXPopUpButton": "popup",
    "AXMenuButton": "menubutton", "AXTextField": "textfield", "AXTextArea": "textarea", "AXComboBox": "combobox",
    "AXLink": "link", "AXMenuItem": "menuitem", "AXTab": "tab", "AXSlider": "slider", "AXSearchField": "search",
    "AXDisclosureTriangle": "disclosure", "AXStaticText": "text", "AXRow": "row", "AXCell": "cell",
    "AXImage": "image", "AXHeading": "heading", "AXGroup": "group",
}


@dataclass
class Item:
    ref: Any                     # AXUIElementRef (or a fake node in tests)
    role: str
    label: str
    value: str = ""
    enabled: bool = True
    actions: list[str] = field(default_factory=list)

    @property
    def is_text(self) -> bool:
        return self.role in TEXT_ROLES

    def line(self, ident: str) -> str:
        role = SHORT_ROLE.get(self.role, self.role.removeprefix("AX").lower())
        out = f'{ident} {role} "{self.label}"'
        if self.value and self.value != self.label:
            out += f' value="{self.value}"'
        if not self.enabled:
            out += " (disabled)"
        return out


def _clean(v: Any, limit: int = 80) -> str:
    if v is None:
        return ""
    s = " ".join(str(v).split())
    return s if len(s) <= limit else s[: limit - 1] + "…"


def walk(root: Any, attr: Callable[[Any, str], Any], actions: Callable[[Any], list[str]],
         max_nodes: int = 2500) -> list[Item]:
    """Breadth-first walk collecting controls a person could act on or read, with a human label."""
    items: list[Item] = []
    queue: deque[Any] = deque([root])
    seen = 0
    while queue and seen < max_nodes:
        el = queue.popleft()
        seen += 1
        role = str(attr(el, "AXRole") or "")
        label = _clean(attr(el, "AXTitle")) or _clean(attr(el, "AXDescription")) or \
            _clean(attr(el, "AXPlaceholderValue")) or _clean(attr(el, "AXHelp"))
        value = _clean(attr(el, "AXValue")) if role != "AXGroup" else ""
        acts = actions(el) if role not in ("AXStaticText", "AXGroup", "AXWindow") else []
        if role == "AXStaticText":
            label = label or value
            value = ""
        actionable = role in ACTIONABLE_ROLES or "AXPress" in acts
        readable = role in ("AXStaticText", "AXHeading") and label
        if (actionable and (label or value or role in TEXT_ROLES)) or readable:
            enabled = attr(el, "AXEnabled")
            items.append(Item(el, role, label or value, value if label else "", enabled is not False, acts))
        for child in attr(el, "AXChildren") or []:
            queue.append(child)
    return items


class UISession:
    """The latest snapshot: which app/window it came from and what each id points to."""

    def __init__(self) -> None:
        self.app_name = ""
        self.pid = 0
        self.items: dict[str, Item] = {}
        self.taken_at = 0.0

    def get(self, ident: str) -> Item | None:
        return self.items.get(ident.strip().lower())


SESSION = UISession()


# ---------------- macOS backend ----------------

class AX:
    def __init__(self) -> None:
        import AppKit
        import ApplicationServices as AS

        self.AS, self.AppKit = AS, AppKit

    def trusted(self) -> bool:
        return bool(self.AS.AXIsProcessTrusted())

    def attr(self, el: Any, name: str) -> Any:
        err, val = self.AS.AXUIElementCopyAttributeValue(el, name, None)
        return val if err == 0 else None

    def actions(self, el: Any) -> list[str]:
        err, names = self.AS.AXUIElementCopyActionNames(el, None)
        return list(names or []) if err == 0 else []

    def set(self, el: Any, name: str, value: Any) -> bool:
        return self.AS.AXUIElementSetAttributeValue(el, name, value) == 0

    def perform(self, el: Any, action: str) -> bool:
        return self.AS.AXUIElementPerformAction(el, action) == 0

    def frame(self, el: Any) -> tuple[float, float, float, float] | None:
        pos, size = self.attr(el, "AXPosition"), self.attr(el, "AXSize")
        if pos is None or size is None:
            return None
        ok1, p = self.AS.AXValueGetValue(pos, self.AS.kAXValueCGPointType, None)
        ok2, s = self.AS.AXValueGetValue(size, self.AS.kAXValueCGSizeType, None)
        return (p.x, p.y, s.width, s.height) if ok1 and ok2 else None

    def running_app(self, name: str | None) -> discovery.Running | None:
        """Live lookup (see discovery.running_apps for why not NSWorkspace)."""
        apps = discovery.running_apps()
        if not name:
            pid = discovery.frontmost_pid()
            return next((a for a in apps if a.pid == pid), None)
        return discovery.find_running(name, apps)

    def snapshot(self, app_name: str | None, wait_s: float = 5.0) -> tuple[str, int, str, list[Item]]:
        # An app opened a moment ago may still be launching: wait for it and its first window.
        deadline = time.monotonic() + wait_s
        app = self.running_app(app_name)
        while app is None and time.monotonic() < deadline:
            time.sleep(0.3)
            app = self.running_app(app_name)
        if app is None:
            raise LookupError(f"{app_name!r} is not running (open it with open_app first)")
        pid, name = app.pid, app.name
        root = self.AS.AXUIElementCreateApplication(pid)
        self.AS.AXUIElementSetMessagingTimeout(root, 1.5)
        # Chromium/Electron only build their accessibility tree when asked
        for flag in ("AXManualAccessibility", "AXEnhancedUserInterface"):
            self.set(root, flag, True)

        def window():
            return self.attr(root, "AXFocusedWindow") or next(iter(self.attr(root, "AXWindows") or []), None)

        win = window()
        while win is None and time.monotonic() < deadline:
            time.sleep(0.3)
            win = window()
        if win is None:
            raise LookupError(f"{name} is running but has no open window (it may be minimized or closed); "
                              "try open_app to bring it forward, or ui_key cmd+n for a new window")
        title = _clean(self.attr(win, "AXTitle"))
        items = walk(win, self.attr, self.actions)
        if len(items) < 5:  # tree may still be building right after enabling accessibility
            time.sleep(0.8)
            items = walk(win, self.attr, self.actions)
        return name, pid, title, items

    def activate(self, pid: int) -> None:
        app = self.AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
        if app is not None:
            app.activateWithOptions_(0)
            time.sleep(0.25)

    # ---- the interface the tools use (ui_win.UIA has the same) ----
    async def call(self, fn: Callable, *args: Any) -> Any:
        return await asyncio.to_thread(fn, *args)

    def press(self, it: Item) -> str:
        """Returns how it was pressed, or "" if it couldn't be."""
        for action in ("AXPress", "AXConfirm", "AXPick", "AXOpen", "AXShowDefaultUI"):
            if action in it.actions and self.perform(it.ref, action):
                return action
        if it.role in ("AXRow", "AXCell") and self.set(it.ref, "AXSelected", True):
            return "select"
        frame = self.frame(it.ref)  # last resort: a real click in the middle of the control
        if frame:
            from ..stream.control import QuartzBackend

            self.activate(SESSION.pid)
            x, y, w, h = frame
            QuartzBackend().click((x + w / 2, y + h / 2), "left", 1)
            return "click"
        return ""

    def type(self, it: Item | None, text: str, submit: bool, replace: bool) -> None:
        from ..stream.control import KEYCODES, QuartzBackend

        keys = QuartzBackend()
        if SESSION.pid:
            self.activate(SESSION.pid)  # typed keys go to the frontmost app
        if it is not None:
            if not self.set(it.ref, "AXFocused", True):
                frame = self.frame(it.ref)
                if frame:
                    x, y, w, h = frame
                    keys.click((x + w / 2, y + h / 2), "left", 1)
            time.sleep(0.15)
            if replace:
                keys.key(KEYCODES["a"], ["cmd"])
                keys.key(KEYCODES["backspace"], [])
        # Code and other long text: paste. Typed key by key, code editors add their own closing brackets and
        # indentation to every line (Go's `{` + Enter gets an extra `}`), so the result no longer compiles.
        if not (("\n" in text or len(text) > 120) and paste_mac(text, keys)):
            keys.text(text)
        if submit:
            time.sleep(0.1)
            keys.key(KEYCODES["enter"], [])

    def valid_keys(self) -> set[str]:
        from ..stream.control import KEYCODES

        return set(KEYCODES)

    def key(self, k: str, mods: list[str]) -> None:
        from ..stream.control import KEYCODES, MOD_FLAGS, QuartzBackend

        if SESSION.pid:
            self.activate(SESSION.pid)
        QuartzBackend().key(KEYCODES[k], [m for m in mods if m in MOD_FLAGS])


def paste_mac(text: str, keys: Any) -> bool:
    """Paste `text` with cmd+V, then put the user's clipboard back. False if the clipboard couldn't be used."""
    from ..stream.control import KEYCODES

    try:
        from AppKit import NSPasteboard, NSPasteboardTypeString

        pb = NSPasteboard.generalPasteboard()
        before = pb.stringForType_(NSPasteboardTypeString)
        pb.clearContents()
        if not pb.setString_forType_(text, NSPasteboardTypeString):
            return False
    except Exception:
        return False
    keys.key(KEYCODES["v"], ["cmd"])
    time.sleep(0.5)  # the app reads the clipboard after the keypress; don't swap it back too early
    if before is not None:
        pb.clearContents()
        pb.setString_forType_(before, NSPasteboardTypeString)
    return True


_ax: AX | None = None


def ax() -> AX:
    global _ax
    if _ax is None:
        _ax = AX()
    return _ax


def backend() -> Any:
    """AX on macOS, UI Automation on Windows. Raises ImportError where neither is available."""
    if IS_WINDOWS:
        from .ui_win import uia

        return uia()
    return ax()


def _not_trusted() -> ToolResult:
    return ToolResult(False, "macOS hasn't given Lapwing Accessibility permission, so it can't read or press "
                      "controls. Ask the user to allow Lapwing in System Settings → Privacy & Security → "
                      "Accessibility, then quit and reopen Lapwing. Meanwhile, offer hand_over.", "no permission")


def _filter(items: list[Item], query: str) -> list[tuple[str, Item]]:
    numbered = [(f"e{i + 1}", it) for i, it in enumerate(items)]
    if not query:
        return numbered
    words = query.lower().split()
    return [(k, it) for k, it in numbered if all(w in f"{it.label} {it.value} {it.role}".lower() for w in words)]


# ---------------- tools ----------------

class _UITool(Tool):
    @staticmethod
    def _allowed() -> ToolResult | None:
        """Pressing and typing need `write` on the app they reach: the snapshot's app, else the front app."""
        from . import appcheck

        try:
            if SESSION.pid:
                appcheck.app_pid(SESSION.pid, SESSION.app_name, "write")
            else:
                appcheck.front("write")
        except PermissionError as e:
            return ToolResult(False, str(e), "blocked by rules")
        return None

    def approval_scope(self, args: dict) -> str | None:
        # same scope as run_applescript for that app, so one approval covers both ways of using it
        return f"app:{SESSION.app_name.lower()}" if SESSION.app_name else None


class UISnapshot(Tool):
    name = "ui_snapshot"
    description = ("Read the controls (buttons, fields, links, menu items, rows, text) of the frontmost app's window, "
                   "or of `app` if given, as lines like 'e12 button \"Play\"'. Use `query` to filter by words "
                   "(e.g. 'play', 'search'). Ids are valid until the next snapshot. Snapshot again after acting."
                   + (" On Windows `app` can also be part of a window's title." if IS_WINDOWS else ""))
    parameters = {"type": "object",
                  "properties": {"app": {"type": "string", "description": "app name; default = frontmost app"},
                                 "query": {"type": "string"},
                                 "limit": {"type": "integer", "description": "max lines (default 120)"}}}
    risk = "low"

    async def run(self, app: str | None = None, query: str = "", limit: int = 120) -> ToolResult:
        try:
            b = backend()
        except ImportError:
            return ToolResult(False, "UI automation isn't available on this computer", "unsupported")
        if not b.trusted():
            return _not_trusted()
        try:
            name, pid, title, items = await b.call(b.snapshot, app)
        except LookupError as e:
            return ToolResult(False, str(e), "not available")
        except OSError as e:  # COM errors on Windows (the app is hung or closed mid-read)
            return ToolResult(False, f"couldn't read {app or 'the window'}: {e}", "read failed")
        from . import appcheck

        try:
            appcheck.app_pid(pid, name, "read")
        except PermissionError as e:  # read here, but never shown to the model
            SESSION.app_name, SESSION.pid, SESSION.items = "", 0, {}
            return ToolResult(False, str(e), "blocked by rules")
        SESSION.app_name, SESSION.pid, SESSION.taken_at = name, pid, time.time()
        SESSION.items = {f"e{i + 1}": it for i, it in enumerate(items)}
        shown = _filter(items, query)
        lines = [it.line(k) for k, it in shown[: max(10, min(limit, 300))]]
        more = len(shown) - len(lines)
        head = f'{name} — window "{title}" — {len(items)} controls'
        if query:
            head += f', {len(shown)} match "{query}"'
        body = "\n".join(lines) or "(nothing matched; try another query or no query)"
        if more > 0:
            body += f"\n… {more} more (use query to narrow)"
        return ToolResult(True, f"{head}\n{body}", f"{name}: {len(shown)} controls")


class UIPress(_UITool):
    name = "ui_press"
    description = ("Press a control from the latest ui_snapshot by id (button, link, row, menu item, checkbox, tab). "
                   "Then snapshot again to confirm what happened.")
    parameters = {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}
    risk = "medium"

    def risk_for(self, args: dict) -> Risk:
        it = SESSION.get(str(args.get("id", "")))
        return "high" if it and DANGEROUS.search(f"{it.label} {it.value}") else "medium"

    def approval_scope(self, args: dict) -> str | None:
        return None if self.risk_for(args) == "high" else super().approval_scope(args)

    def approval_reason(self, args: dict) -> str:
        it = SESSION.get(str(args.get("id", "")))
        what = f'press "{it.label}"' if it else "press a control"
        if self.risk_for(args) == "high":
            return f"{what} in {SESSION.app_name}? This may send, delete or pay for something."
        return f"Let Lapwing control {SESSION.app_name} for this chat (first step: {what})"

    async def run(self, id: str) -> ToolResult:
        it = SESSION.get(id)
        if it is None:
            return ToolResult(False, f"unknown id {id!r}; take a new ui_snapshot", "stale id")
        if blocked := await asyncio.to_thread(self._allowed):
            return blocked
        b = backend()
        try:
            how = await b.call(b.press, it)
        except OSError as e:
            return ToolResult(False, f'could not press "{it.label}": {e}', "press failed")
        if not how:
            return ToolResult(False, f'could not press "{it.label}"', "press failed")
        await asyncio.sleep(0.4)  # let the app react before the next snapshot
        return ToolResult(True, f'pressed {it.line(id)} via {how}', f'press "{it.label}"')


class UIType(_UITool):
    name = "ui_type"
    description = ("Type text into a field from the latest ui_snapshot (focuses it first), or into whatever has focus "
                   "if no id is given. Set submit=true to press Return afterwards (e.g. to run a search).")
    parameters = {"type": "object",
                  "properties": {"id": {"type": "string"}, "text": {"type": "string"},
                                 "submit": {"type": "boolean"},
                                 "replace": {"type": "boolean", "description": "clear the field first (default); "
                                             "false adds to the end"}},
                  "required": ["text"]}
    risk = "medium"

    repeat_limit = 3  # the same text into the same field over and over means it isn't working

    def approval_reason(self, args: dict) -> str:
        typed = _clean(args.get("text"), 40)
        return f'Let Lapwing control {SESSION.app_name} for this chat (first step: type "{typed}")'

    async def run(self, text: str, id: str | None = None, submit: bool = False,
                  replace: bool = True) -> ToolResult:
        it = SESSION.get(id) if id else None
        if id and it is None:
            return ToolResult(False, f"unknown id {id!r}; take a new ui_snapshot", "stale id")
        if blocked := await asyncio.to_thread(self._allowed):
            return blocked
        b = backend()
        try:
            await b.call(b.type, it, text, submit, replace)
        except OSError as e:
            return ToolResult(False, f"could not type: {e}", "type failed")
        await asyncio.sleep(0.5)
        where = f' into "{it.label}"' if it else ""
        return ToolResult(True, f"typed {len(text)} chars{where}" + (" and pressed Return" if submit else ""),
                          f"type{where}")


KEY_ALIASES = {"esc": "escape", "return": "enter", "del": "delete", "pgdn": "pagedown", "pgup": "pageup",
               "page_down": "pagedown", "page_up": "pageup", "spacebar": "space", "arrowup": "up",
               "arrowdown": "down", "arrowleft": "left", "arrowright": "right", "bksp": "backspace"}


class UIKey(_UITool):
    name = "ui_key"
    description = ("Press a key or shortcut in the app from the latest snapshot (or the frontmost app), e.g. "
                   "key='space', key='enter', key='l' with mods=['cmd'], key='down'. Keys: letters, digits, enter, "
                   "tab, space, escape, backspace, delete, up, down, left, right, home, end, pageup, pagedown."
                   + (" On Windows cmd means Ctrl (cmd+c = Ctrl+C)." if IS_WINDOWS else ""))
    parameters = {"type": "object",
                  "properties": {"key": {"type": "string"},
                                 "mods": {"type": "array", "items": {"type": "string",
                                                                     "enum": ["cmd", "shift", "alt", "ctrl"]}}},
                  "required": ["key"]}
    risk = "medium"

    repeat_limit = 5

    def risk_for(self, args: dict) -> Risk:
        # cmd+q / cmd+w / cmd+delete can close or delete things (on Windows cmd and ctrl are both Ctrl)
        mods, key = set(args.get("mods") or []), str(args.get("key", "")).lower()
        return "high" if mods & {"cmd", "ctrl"} and key in ("q", "w", "backspace", "delete") else "medium"

    def approval_scope(self, args: dict) -> str | None:
        return None if self.risk_for(args) == "high" else super().approval_scope(args)

    def approval_reason(self, args: dict) -> str:
        combo = "+".join([*(args.get("mods") or []), str(args.get("key", ""))])
        return f"Let Lapwing control {SESSION.app_name or 'the front app'} for this chat (press {combo})"

    async def run(self, key: str, mods: list[str] | None = None) -> ToolResult:
        b = backend()
        k, valid = KEY_ALIASES.get(key.lower().strip(), key.lower().strip()), b.valid_keys()
        if k not in valid:
            return ToolResult(False, f"unknown key {key!r}. Valid keys: {', '.join(sorted(valid))}. "
                              "Brightness and volume aren't keys here: use display_brightness or media set_volume.",
                              "bad key")
        mods = [m for m in (mods or []) if m in ("cmd", "shift", "alt", "ctrl")]
        if blocked := await asyncio.to_thread(self._allowed):
            return blocked
        try:
            await b.call(b.key, k, mods)
        except OSError as e:
            return ToolResult(False, f"could not press {key}: {e}", "key failed")
        await asyncio.sleep(0.4)
        return ToolResult(True, f"pressed {'+'.join([*mods, k])}", f"key {'+'.join([*mods, k])}")
