"""Which app owns which window on screen (macOS and Windows), for the app permission rules in policy.py.

Each window comes with the ids a rule can name, casefolded: on macOS the bundle id and the app's name
(com.spotify.client, spotify); on Windows the program, the program with its window class, and the program's
name without .exe (spotify.exe, spotify.exe:chrome_widgetwin_1, spotify). File Explorer windows are
explorer.exe:cabinetwclass, so the taskbar and Start menu (also explorer.exe) aren't File Explorer.

Coordinates are global, like the input backends': points on macOS, pixels on Windows (DPI-aware).
"""
from __future__ import annotations

import logging
from dataclasses import dataclass

from .osinfo import IS_MAC, IS_WINDOWS

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class AppWin:
    ids: tuple[str, ...]
    name: str
    pid: int
    rect: tuple[float, float, float, float]  # x, y, width, height
    owned: bool = True  # False: a system window (macOS menu bar) that acts for the frontmost app

    def contains(self, x: float, y: float) -> bool:
        rx, ry, rw, rh = self.rect
        return rx <= x < rx + rw and ry <= y < ry + rh


def windows() -> list[AppWin]:
    """Windows on screen, front to back."""
    try:
        if IS_MAC:
            return _mac_windows()
        if IS_WINDOWS:
            return _win_windows()
    except Exception:
        log.exception("appwin: couldn't list windows")
    return []


def at(x: float, y: float) -> AppWin | None:
    """The app whose window is on top at (x, y); for the macOS menu bar, the frontmost app."""
    if IS_WINDOWS:
        try:
            return _win_at(x, y)
        except Exception:
            log.exception("appwin: couldn't find the window at a point")
            return None
    for w in windows():
        if w.contains(x, y):
            return w if w.owned else front()
    return None


def front() -> AppWin | None:
    """The app that gets typing (the frontmost app)."""
    try:
        if IS_MAC:
            from .tools import discovery

            pid = discovery.frontmost_pid()
            return AppWin(ids_for_pid(pid), _mac_name(pid), pid, (0, 0, 0, 0)) if pid else None
        if IS_WINDOWS:
            from . import win

            hwnd = win.foreground_window()
            return _win_app(hwnd) if hwnd else None
    except Exception:
        log.exception("appwin: couldn't find the frontmost app")
    return None


# ---------------- macOS ----------------
_bundles: dict[int, str] = {}


def ids_for_pid(pid: int) -> tuple[str, ...]:
    if IS_WINDOWS:
        from . import win

        stem = win.process_name(pid).casefold()  # without .exe
        return (f"{stem}.exe", stem) if stem else ()
    name = _mac_name(pid)
    return tuple(i for i in (_mac_bundle(pid), name.casefold()) if i)


def _mac_bundle(pid: int) -> str:
    if pid not in _bundles:
        from AppKit import NSRunningApplication

        app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
        _bundles[pid] = str(app.bundleIdentifier() or "").casefold() if app else ""
    return _bundles[pid]


def _mac_name(pid: int) -> str:
    from AppKit import NSRunningApplication

    app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
    return str(app.localizedName() or "") if app else ""


def _mac_windows() -> list[AppWin]:
    import Quartz as Q

    out = []
    for w in Q.CGWindowListCopyWindowInfo(Q.kCGWindowListOptionOnScreenOnly, Q.kCGNullWindowID) or []:
        b = w.get("kCGWindowBounds") or {}
        rect = (float(b.get("X", 0)), float(b.get("Y", 0)), float(b.get("Width", 0)), float(b.get("Height", 0)))
        if rect[2] <= 0 or rect[3] <= 0 or not w.get("kCGWindowAlpha", 1):
            continue
        pid = int(w.get("kCGWindowOwnerPID", 0))
        name = str(w.get("kCGWindowOwnerName") or "")
        bundle = _mac_bundle(pid)
        ids = tuple(i for i in (bundle, name.casefold()) if i)
        # the menu bar's app menus belong to the Window Server, but act for the frontmost app
        out.append(AppWin(ids, name, pid, rect, owned=bool(bundle)))
    return out


# ---------------- Windows ----------------
GA_ROOT = 2
DWMWA_CLOAKED = 14
DWMWA_EXTENDED_FRAME_BOUNDS = 9


def _win_api():
    import ctypes
    from ctypes import wintypes

    u, dwm = ctypes.windll.user32, ctypes.windll.dwmapi  # type: ignore[attr-defined]
    u.GetAncestor.argtypes, u.GetAncestor.restype = [wintypes.HWND, wintypes.UINT], wintypes.HWND
    u.WindowFromPoint.argtypes, u.WindowFromPoint.restype = [wintypes.POINT], wintypes.HWND
    u.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    u.IsWindowVisible.argtypes = u.IsIconic.argtypes = [wintypes.HWND]
    u.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    dwm.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
    return ctypes, wintypes, u, dwm


def _win_app(hwnd: int, rect: tuple[float, float, float, float] = (0, 0, 0, 0)) -> AppWin:
    ctypes, wintypes, u, _ = _win_api()
    pid = wintypes.DWORD()
    u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    exe = _exe(pid.value)
    buf = ctypes.create_unicode_buffer(256)
    u.GetClassNameW(hwnd, buf, 256)
    cls = buf.value.casefold()
    if exe == "applicationframehost.exe":  # Store apps draw in a child window of their own process
        child = _uwp_child(hwnd, pid.value)
        if child:
            exe, pid.value = child
    stem = exe.removesuffix(".exe")
    return AppWin((exe, f"{exe}:{cls}", stem), stem, pid.value, rect)


def _uwp_child(hwnd: int, host_pid: int) -> tuple[str, int] | None:
    ctypes, wintypes, u, _ = _win_api()
    found: list[tuple[str, int]] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(child, _lp):
        pid = wintypes.DWORD()
        u.GetWindowThreadProcessId(child, ctypes.byref(pid))
        if pid.value != host_pid:
            found.append((_exe(pid.value), pid.value))
            return False
        return True

    u.EnumChildWindows(hwnd, each, 0)
    return found[0] if found and found[0][0] != ".exe" else None


def _exe(pid: int) -> str:
    from . import win

    return win.process_name(pid).casefold() + ".exe"  # process_name drops the .exe


def _win_rect(hwnd: int) -> tuple[float, float, float, float] | None:
    ctypes, wintypes, u, dwm = _win_api()
    r = wintypes.RECT()
    # the visible frame (GetWindowRect includes invisible resize borders)
    if dwm.DwmGetWindowAttribute(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(r), ctypes.sizeof(r)) != 0:
        u.GetWindowRect(hwnd, ctypes.byref(r))
    w, h = r.right - r.left, r.bottom - r.top
    return (float(r.left), float(r.top), float(w), float(h)) if w > 0 and h > 0 else None


def _win_windows() -> list[AppWin]:
    ctypes, wintypes, u, dwm = _win_api()
    out: list[AppWin] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _lp):
        if not u.IsWindowVisible(hwnd) or u.IsIconic(hwnd):
            return True
        cloaked = wintypes.DWORD()
        dwm.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
        if cloaked.value:  # on another virtual desktop, or a suspended Store app
            return True
        rect = _win_rect(hwnd)
        if rect:
            out.append(_win_app(hwnd, rect))
        return True

    u.EnumWindows(each, 0)  # top of the z-order first
    return out


def _win_at(x: float, y: float) -> AppWin | None:
    _, wintypes, u, _ = _win_api()
    hwnd = u.WindowFromPoint(wintypes.POINT(int(x), int(y)))
    if not hwnd:
        return None
    root = u.GetAncestor(hwnd, GA_ROOT) or hwnd
    return _win_app(root, _win_rect(root) or (0, 0, 0, 0))


def ids_for_name(name: str) -> tuple[str, ...]:
    """Ids for an app the agent names (to open, script or control it): its name, plus its bundle id on macOS
    or its program on Windows when it can be found."""
    from .tools import discovery

    ids = {name.strip().casefold().removesuffix(".app")}
    alias = discovery.ALIASES.get(name.strip().lower())
    if alias:
        ids.add(alias.casefold())
    app = discovery.exact_app(name)
    if app is not None and app.kind == "app":
        ids.add(app.name.casefold())
        if IS_MAC:
            ids.add(discovery.bundle_id(app.path).casefold())
    try:
        running = discovery.find_running(name) if IS_MAC else None
        if running:
            ids.update(ids_for_pid(running.pid))
        if IS_WINDOWS:
            ids.update(i for w in windows() for i in w.ids if w.name in ids)
    except Exception:
        log.debug("appwin: no running app for %r", name, exc_info=True)
    return tuple(i for i in ids if i)


# ---------------- hiding windows in a picture of the screen ----------------
Rect = tuple[float, float, float, float]


Layer = tuple[Rect, bool]  # a window's place on screen, and whether it's hidden


def hidden_layers(level_of) -> list[Layer]:
    """Every window on screen, front to back, marked hidden when its app's level (level_of(ids)) is `none`;
    [] when nothing is hidden (nothing to paint)."""
    layers = [(w.rect, w.owned and level_of(w.ids) == "none") for w in windows()]
    return layers if any(hidden for _, hidden in layers) else []


def black_out(img, layers: list[Layer], display: Rect) -> None:
    """Paint what hidden windows show dark in img (an HxWxC numpy array of `display`), in place. Windows are
    laid back to front, so a visible window in front of a hidden one (the desktop, a big window behind)
    stays visible, and what a hidden window covers goes dark."""
    import math

    import numpy as np

    left, top, dw, dh = display
    h, w = img.shape[:2]
    sx, sy = w / dw, h / dh
    mask = np.zeros((h, w), bool)
    for (rx, ry, rw, rh), hidden in reversed(layers):
        x0, y0 = max(0, math.floor((rx - left) * sx)), max(0, math.floor((ry - top) * sy))
        x1, y1 = min(w, math.ceil((rx + rw - left) * sx)), min(h, math.ceil((ry + rh - top) * sy))
        if x1 > x0 and y1 > y0:
            mask[y0:y1, x0:x1] = hidden
    img[mask, :3] = 28


def default_browser_ids() -> tuple[str, ...]:
    """The browser that opens web links, as rule ids (() if unknown)."""
    try:
        if IS_MAC:
            from AppKit import NSURL, NSWorkspace

            url = NSWorkspace.sharedWorkspace().URLForApplicationToOpenURL_(NSURL.URLWithString_("https://x.com"))
            if url is None:
                return ()
            from .tools import discovery

            path = str(url.path())
            name = path.rstrip("/").rsplit("/", 1)[-1].removesuffix(".app")
            return tuple(i for i in (discovery.bundle_id(path).casefold(), name.casefold()) if i)
        if IS_WINDOWS:
            import winreg

            key = r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
                prog = str(winreg.QueryValueEx(k, "ProgId")[0]).lower()
            for tag, exe in (("chrome", "chrome.exe"), ("msedge", "msedge.exe"), ("firefox", "firefox.exe"),
                             ("brave", "brave.exe"), ("opera", "opera.exe"), ("vivaldi", "vivaldi.exe")):
                if tag in prog:
                    return (exe, exe.removesuffix(".exe"))
    except Exception:
        log.debug("appwin: no default browser", exc_info=True)
    return ()
