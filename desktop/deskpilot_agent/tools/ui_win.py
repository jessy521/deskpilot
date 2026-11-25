"""Windows backend for the ui_* tools: UI Automation (what Narrator and other screen readers use).

Works with normal Windows apps, Store apps, Chrome/Edge and Electron apps. Talks to UIAutomationCore through
comtypes. All UI Automation calls run on one background thread (COM objects stay on the thread that made
them), with short timeouts so a frozen app can't hang the agent.

Produces the same Items as the macOS backend: roles use the macOS names (AXButton…) so ui.py's labels,
filters and safety rules apply unchanged.
"""
from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from .. import win
from . import discovery
from .ui import SESSION, Item, _clean


class NotInFront(OSError):
    """The target window couldn't be brought to the front, so nothing was sent."""

# UI Automation ids (UIAutomationClient.h)
P_NAME, P_CONTROL_TYPE, P_ENABLED, P_OFFSCREEN = 30005, 30003, 30010, 30022
P_HELP, P_CLASS, P_VALUE = 30013, 30012, 30045
P_HAS_INVOKE, P_HAS_TOGGLE, P_HAS_SELECT, P_HAS_EXPAND, P_HAS_VALUE, P_HAS_LEGACY = (
    30031, 30041, 30036, 30028, 30043, 30090)
PAT_INVOKE, PAT_VALUE, PAT_EXPAND, PAT_SELECT, PAT_TOGGLE, PAT_LEGACY = 10000, 10002, 10005, 10010, 10015, 10018
SCOPE_CHILDREN, SCOPE_DESCENDANTS = 2, 4
UIA_E_TIMEOUT = -2146233083  # 0x80131505
MAX_ITEMS = 2500

CONTROL_TYPES = {
    50000: "AXButton", 50002: "AXCheckBox", 50003: "AXComboBox", 50004: "AXTextField", 50005: "AXLink",
    50006: "AXImage", 50007: "AXRow", 50008: "AXList", 50009: "AXMenu", 50011: "AXMenuItem",
    50013: "AXRadioButton", 50015: "AXSlider", 50016: "AXIncrementor", 50018: "AXTabGroup", 50019: "AXTab",
    50020: "AXStaticText", 50021: "AXToolbar", 50023: "AXTree", 50024: "AXRow", 50025: "AXCustom",
    50026: "AXGroup", 50029: "AXRow", 50030: "AXTextArea", 50031: "AXMenuButton", 50032: "AXWindow",
    50033: "AXPane", 50035: "AXButton", 50036: "AXTable",
}
ACTIONABLE = {"AXButton", "AXCheckBox", "AXComboBox", "AXTextField", "AXTextArea", "AXLink", "AXRow",
              "AXMenuItem", "AXRadioButton", "AXSlider", "AXIncrementor", "AXTab", "AXMenuButton"}
SKIP_WINDOW_CLASSES = {"Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Progman", "WorkerW"}
_CACHED = (P_NAME, P_CONTROL_TYPE, P_ENABLED, P_OFFSCREEN, P_HELP, P_VALUE,
           P_HAS_INVOKE, P_HAS_TOGGLE, P_HAS_SELECT, P_HAS_EXPAND, P_HAS_VALUE, P_HAS_LEGACY)
_PATTERN_FLAGS = ((P_HAS_INVOKE, "invoke"), (P_HAS_TOGGLE, "toggle"), (P_HAS_SELECT, "select"),
                  (P_HAS_EXPAND, "expand"), (P_HAS_VALUE, "value"), (P_HAS_LEGACY, "default"))


def to_item(ref: Any, get: Callable[[int], Any]) -> Item | None:
    """One element's cached properties → an Item, or None if it's nothing a person would act on or read.
    `get(property_id)` returns the value (separate so tests can feed plain dicts)."""
    role = CONTROL_TYPES.get(int(get(P_CONTROL_TYPE) or 0), "AXUnknown")
    label = _clean(get(P_NAME)) or _clean(get(P_HELP))
    value = _clean(get(P_VALUE)) if get(P_HAS_VALUE) else ""
    acts = [name for pid, name in _PATTERN_FLAGS if get(pid)]
    if role == "AXStaticText":
        # Keep off-screen text: browsers mark text inside scroll areas off-screen (e.g. a program's output).
        # Off-screen bare numbers are line-number gutters in code editors: noise.
        if not label or (get(P_OFFSCREEN) and label.isdigit()):
            return None
        return Item(ref, role, label)
    actionable = role in ACTIONABLE or any(a in acts for a in ("invoke", "toggle", "select", "expand"))
    if not actionable or not (label or value or role in ("AXTextField", "AXTextArea", "AXComboBox")):
        return None
    if role in ("AXCustom", "AXPane", "AXGroup", "AXUnknown", "AXImage") and "invoke" in acts:
        role = "AXButton"  # a clickable thing that doesn't say what it is reads best as a button
    return Item(ref, role, label or value, value if label else "", get(P_ENABLED) is not False, acts)


class UIA:
    def __init__(self) -> None:
        import comtypes  # noqa: F401  (ImportError here means "not available")

        self._ex = ThreadPoolExecutor(1, thread_name_prefix="ui-automation", initializer=self._init_thread)
        self.uia: Any = None
        self.hwnd = 0
        self._seen: set[int] = set()  # windows we've read before

    @staticmethod
    def _init_thread() -> None:
        import comtypes

        comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)

    def _setup(self) -> None:
        if self.uia is not None:
            return
        import comtypes.client

        lib = comtypes.client.GetModule("UIAutomationCore.dll")
        self.lib = lib
        try:  # Windows 8+: lets us cap how long a hung app can block us
            self.uia = comtypes.client.CreateObject(lib.CUIAutomation8, interface=lib.IUIAutomation2)
            self.uia.ConnectionTimeout, self.uia.TransactionTimeout = 2000, 5000
        except (OSError, AttributeError):
            self.uia = comtypes.client.CreateObject(lib.CUIAutomation, interface=lib.IUIAutomation)

    async def call(self, fn: Callable, *args: Any) -> Any:
        def run() -> Any:
            self._setup()
            return fn(*args)
        return await asyncio.get_running_loop().run_in_executor(self._ex, run)

    @staticmethod
    def trusted() -> bool:
        return True  # Windows needs no permission for this (admin windows just can't be read; see snapshot)

    # ---- windows and apps ----
    def windows(self) -> list[tuple[int, str, str, int]]:
        """Visible top-level windows: (hwnd, title, exe name without .exe, pid)."""
        out = []
        kids = self.uia.GetRootElement().FindAll(SCOPE_CHILDREN, self.uia.CreateTrueCondition())
        for i in range(kids.Length):
            el = kids.GetElement(i)
            try:
                hwnd, title, cls, pid = (el.CurrentNativeWindowHandle, el.CurrentName or "", el.CurrentClassName,
                                         el.CurrentProcessId)
            except OSError:
                continue
            if not hwnd or not title or cls in SKIP_WINDOW_CLASSES:
                continue
            out.append((int(hwnd), title, win.process_name(pid), pid))
        return out

    @staticmethod
    def app_label(title: str, exe: str) -> str:
        """'Untitled - Notepad' → 'Notepad'; Store apps (shown by ApplicationFrameHost) → their title."""
        if exe.lower() == "applicationframehost" or not exe:
            return title
        tail = title.replace("​", "").rsplit(" - ", 1)[-1].strip()
        return tail if " - " in title else exe

    def find_window(self, app: str | None) -> tuple[int, str, str, int] | None:
        wins = self.windows()
        if not app:
            fg = win.foreground_window()
            return next((w for w in wins if w[0] == fg), None)

        def best(w: tuple[int, str, str, int]) -> float:
            hwnd, title, exe, _ = w
            label = self.app_label(title, exe)
            s = max(discovery.score(app, label), discovery.score(app, exe), 0.9 * discovery.score(app, title))
            return s + (0.01 if hwnd == win.foreground_window() else 0)  # tie → the one in front
        ranked = sorted(wins, key=best, reverse=True)
        return ranked[0] if ranked and best(ranked[0]) >= 0.6 else None

    def snapshot(self, app_name: str | None, wait_s: float = 5.0) -> tuple[str, int, str, list[Item]]:
        deadline = time.monotonic() + wait_s
        w = self.find_window(app_name)
        while w is None and app_name and time.monotonic() < deadline:  # it may still be opening
            time.sleep(0.4)
            w = self.find_window(app_name)
        if w is None:
            open_now = sorted({self.app_label(t, e) for _, t, e, _ in self.windows()})
            raise LookupError(f"no open window matches {app_name!r} (open it with open_app first). "
                              f"Open windows: {', '.join(open_now) or 'none'}")
        hwnd, title, exe, pid = w
        self.hwnd = hwnd
        root = self.uia.ElementFromHandle(hwnd)
        items = self._items(root)
        if hwnd not in self._seen or len(items) < 5:
            # Chromium/Electron (Edge, Chrome, Spotify, VS Code…) only build a page's tree once someone asks:
            # the first read of a window shows the browser's buttons but not the page. Ask again shortly.
            self._seen.add(hwnd)
            time.sleep(0.8)
            items = self._items(root)
        if not items and win.is_elevated_window(pid):
            raise LookupError(f"{self.app_label(title, exe)} is running as administrator, so Windows doesn't let "
                              "Lapwing read or control it. Offer hand_over.")
        return self.app_label(title, exe), pid, _clean(title), items

    def _items(self, root: Any) -> list[Item]:
        cache = self.uia.CreateCacheRequest()
        for pid in _CACHED:
            cache.AddProperty(pid)
        found = root.FindAllBuildCache(SCOPE_DESCENDANTS, self.uia.ControlViewCondition, cache)
        items: list[Item] = []
        for i in range(min(found.Length, MAX_ITEMS * 2)):
            el = found.GetElement(i)
            it = to_item(el, el.GetCachedPropertyValue)
            if it is not None:
                items.append(it)
                if len(items) >= MAX_ITEMS:
                    break
        return items

    # ---- acting ----
    def activate(self) -> None:
        """Bring the snapshot's window to the front, or raise: keys and clicks must never land in another
        window (e.g. a chat box) because this one couldn't be focused."""
        if not self.hwnd:
            raise NotInFront("take a ui_snapshot of the app first")
        if not win.bring_to_front(self.hwnd):
            front = win.foreground_window()
            what = win.window_process(front) if front else "nothing"
            raise NotInFront(f"Windows didn't let Lapwing bring {SESSION.app_name or 'the app'} to the front "
                             f"({what} is in front), so nothing was typed or clicked. Try again, or offer "
                             "hand_over")
        time.sleep(0.2)

    def _pattern(self, el: Any, pattern_id: int, iface: str) -> Any:
        return el.GetCurrentPattern(pattern_id).QueryInterface(getattr(self.lib, iface))

    def press(self, it: Item) -> str:
        el = it.ref
        steps: list[tuple[str, Callable[[], Any]]] = [
            ("invoke", lambda: self._pattern(el, PAT_INVOKE, "IUIAutomationInvokePattern").Invoke()),
            ("toggle", lambda: self._pattern(el, PAT_TOGGLE, "IUIAutomationTogglePattern").Toggle()),
            ("select", lambda: self._pattern(el, PAT_SELECT, "IUIAutomationSelectionItemPattern").Select()),
            ("expand", lambda: self._expand_or_collapse(el)),
            ("default", lambda: self._pattern(el, PAT_LEGACY, "IUIAutomationLegacyIAccessiblePattern")
             .DoDefaultAction()),
        ]
        for name, act in steps:
            if name not in it.actions:
                continue
            try:
                act()
                return name
            except OSError as e:
                if getattr(e, "hresult", None) == UIA_E_TIMEOUT:
                    return f"{name} (the app is still busy, e.g. a dialog opened)"
        return "click" if self._click(el) else ""

    def _expand_or_collapse(self, el: Any) -> None:
        p = self._pattern(el, PAT_EXPAND, "IUIAutomationExpandCollapsePattern")
        p.Collapse() if p.CurrentExpandCollapseState == 1 else p.Expand()  # 1 = expanded

    def _click(self, el: Any) -> bool:
        try:
            r = el.CurrentBoundingRectangle
        except OSError:
            return False
        if r.right <= r.left or r.bottom <= r.top:
            return False
        self.activate()
        win.cursor_to((r.left + r.right) / 2, (r.top + r.bottom) / 2)
        win.click("left")
        return True

    def type(self, it: Item | None, text: str, submit: bool, replace: bool) -> None:
        self.activate()  # typed keys go to the window in front
        if it is not None:
            try:
                it.ref.SetFocus()
            except OSError:
                self._click(it.ref)
            time.sleep(0.15)
            if replace and self._set_value(it, text):
                pass  # exact and instant (any language, emoji), like pasting
            else:
                if replace:
                    win.press("a", ["ctrl"])
                    win.press("backspace", [])
                else:
                    win.press("end", ["ctrl"])  # add to the end, not wherever the cursor happens to be
                self._enter_text(text)
        else:
            self._enter_text(text)
        if submit:
            time.sleep(0.1)
            win.press("enter", [])

    @staticmethod
    def _enter_text(text: str) -> None:
        # Code and other long text: paste (instant, line breaks intact, no auto-indent). Short text: type.
        if ("\n" in text or len(text) > 120) and win.paste_text(text):
            return
        win.type_text(text)

    def _set_value(self, it: Item, text: str) -> bool:
        """Set an editable field's whole text through UI Automation; False if it doesn't support that."""
        if "value" not in it.actions:
            return False
        try:
            p = self._pattern(it.ref, PAT_VALUE, "IUIAutomationValuePattern")
            if p.CurrentIsReadOnly:
                return False
            p.SetValue(text)
            return p.CurrentValue == text  # if it didn't stick, the caller clears the field and types instead
        except OSError:
            return False

    @staticmethod
    def valid_keys() -> set[str]:
        return set(win.VK)

    def key(self, k: str, mods: list[str]) -> None:
        self.activate()
        win.press(k, mods)


_uia: UIA | None = None


def uia() -> UIA:
    global _uia
    if _uia is None:
        _uia = UIA()
    return _uia

