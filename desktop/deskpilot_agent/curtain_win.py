"""Windows host for the privacy curtain (see curtain.py): drawn by the agent itself, on its own thread.

  * A black, topmost, click-through window over every monitor, with SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)
    so screen capture (Desktop Duplication, BitBlt) shows what is underneath it (Windows 10 2004 or later).
  * Low-level keyboard and mouse hooks that drop everything not flagged as injected: the PC's own keyboard and
    mouse stop working, while Lapwing's take-over and the agent (SendInput, flagged injected) keep working.
  * Esc held for 3 s at the PC: lock, then take the curtain down (so nobody is stuck in front of a black screen).
  * Task Manager in front (reached with Ctrl+Alt+Del, which no program can block): lock at once.

If the hooks are ever too slow, Windows removes them by itself: the PC's input comes back, the curtain stays.
Plain ctypes, safe to import on other systems (nothing runs until show()).
"""
from __future__ import annotations

import ctypes
import logging
import sys
import threading
import time
from collections.abc import Callable

log = logging.getLogger(__name__)

ESC_HOLD_S = 3.0
TEXT = "This computer is being used remotely with Lapwing."

WDA_EXCLUDEFROMCAPTURE = 0x11
WH_KEYBOARD_LL, WH_MOUSE_LL = 13, 14
LLKHF_INJECTED, LLMHF_INJECTED = 0x10, 0x01
WM_KEYDOWN, WM_SYSKEYDOWN, WM_KEYUP, WM_SYSKEYUP = 0x100, 0x104, 0x101, 0x105
WM_PAINT, WM_TIMER, WM_DESTROY, WM_CLOSE, WM_QUIT = 0x000F, 0x0113, 0x0002, 0x0010, 0x0012
VK_ESCAPE = 0x1B
WS_POPUP = 0x80000000
WS_EX_TOPMOST, WS_EX_TOOLWINDOW, WS_EX_TRANSPARENT, WS_EX_LAYERED, WS_EX_NOACTIVATE = (
    0x8, 0x80, 0x20, 0x80000, 0x08000000)
SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 76, 77, 78, 79
SM_CXSCREEN, SM_CYSCREEN = 0, 1
SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE = 0x1, 0x2, 0x10
HWND_TOPMOST = -1
SW_SHOWNOACTIVATE = 4
LWA_ALPHA = 0x2
BLACK_BRUSH = 4
DT_CENTER, DT_VCENTER, DT_SINGLELINE = 0x1, 0x4, 0x20
TIMER_MS = 250


class EscHold:
    """Esc held down for `hold_s` (auto-repeat may or may not keep sending key-downs)."""

    def __init__(self, hold_s: float = ESC_HOLD_S):
        self.hold_s = hold_s
        self.down_at: float | None = None

    def down(self, now: float) -> None:
        if self.down_at is None:
            self.down_at = now

    def up(self) -> None:
        self.down_at = None

    def due(self, now: float) -> bool:
        return self.down_at is not None and now - self.down_at >= self.hold_s


def supported() -> bool:
    """WDA_EXCLUDEFROMCAPTURE needs Windows 10 2004 (build 19041) or later."""
    try:
        return sys.platform == "win32" and sys.getwindowsversion().build >= 19041
    except AttributeError:
        return False


class WinHost:
    def __init__(self, lock: Callable[[], bool] | None = None):
        self._lock = lock or _lock_workstation
        self._thread: threading.Thread | None = None
        self._tid = 0
        self._ready = threading.Event()
        self._error: str | None = None
        self._reason: str | None = None  # set on the curtain's thread, read by poll()
        self.esc = EscHold()

    # ---- the Host interface (curtain.py) ----
    def unavailable(self) -> str | None:
        return None if supported() else "The privacy curtain needs Windows 10 version 2004 or later."

    def show(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._ready.clear()
        self._error, self._reason = None, None
        self.esc = EscHold()
        self._thread = threading.Thread(target=self._run, name="privacy-curtain", daemon=True)
        self._thread.start()
        if not self._ready.wait(5):
            raise RuntimeError("the curtain window didn't appear")
        if self._error:
            raise RuntimeError(self._error)
        log.info("privacy curtain: on")

    def hide(self) -> None:
        t = self._thread
        if t is None:
            return
        if t.is_alive() and self._tid:
            _u().PostThreadMessageW(self._tid, WM_QUIT, 0, 0)
            t.join(5)
        self._thread = None
        log.info("privacy curtain: off")

    def poll(self) -> str | None:
        r, self._reason = self._reason, None
        return r

    # ---- the curtain's thread ----
    def _run(self) -> None:
        from ctypes import wintypes as w

        u, k, g = _u(), _k(), _g()
        self._tid = k.GetCurrentThreadId()
        hinst = k.GetModuleHandleW(None)
        hwnd = 0
        hooks: list[int] = []
        try:
            self._wndproc = WNDPROC(self._wnd_proc)  # kept on self: ctypes callbacks must outlive their use
            wc = WNDCLASSW()
            wc.lpfnWndProc = self._wndproc
            wc.hInstance = hinst
            wc.hbrBackground = g.GetStockObject(BLACK_BRUSH)
            wc.lpszClassName = "LapwingPrivacyCurtain"
            if not u.RegisterClassW(ctypes.byref(wc)) and ctypes.get_last_error() != 1410:  # 1410: already there
                raise OSError(f"RegisterClassW failed ({ctypes.get_last_error()})")
            x, y = u.GetSystemMetrics(SM_XVIRTUALSCREEN), u.GetSystemMetrics(SM_YVIRTUALSCREEN)
            cx, cy = u.GetSystemMetrics(SM_CXVIRTUALSCREEN), u.GetSystemMetrics(SM_CYVIRTUALSCREEN)
            self._origin = (x, y)
            hwnd = u.CreateWindowExW(WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TRANSPARENT
                                     | WS_EX_LAYERED, wc.lpszClassName, "Lapwing privacy curtain", WS_POPUP,
                                     x, y, cx, cy, None, None, hinst, None)
            if not hwnd:
                raise OSError(f"CreateWindowExW failed ({ctypes.get_last_error()})")
            self._hwnd = hwnd
            u.SetLayeredWindowAttributes(hwnd, 0, 255, LWA_ALPHA)
            # before it is shown: never let a frame of it reach the phone
            if not u.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE):
                raise OSError(f"SetWindowDisplayAffinity failed ({ctypes.get_last_error()})")
            u.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
            self._kb = HOOKPROC(self._kb_proc)
            self._ms = HOOKPROC(self._ms_proc)
            for kind, proc in ((WH_KEYBOARD_LL, self._kb), (WH_MOUSE_LL, self._ms)):
                h = u.SetWindowsHookExW(kind, proc, hinst, 0)
                if not h:
                    raise OSError(f"SetWindowsHookExW failed ({ctypes.get_last_error()})")
                hooks.append(h)
            u.SetTimer(hwnd, 1, TIMER_MS, None)
        except Exception as e:
            self._error = f"couldn't put up the curtain: {e}"
            log.warning("privacy curtain: %s", self._error)
            for h in hooks:
                u.UnhookWindowsHookEx(h)
            if hwnd:
                u.DestroyWindow(hwnd)
            self._ready.set()
            return
        self._ready.set()
        msg = w.MSG()
        while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            u.TranslateMessage(ctypes.byref(msg))
            u.DispatchMessageW(ctypes.byref(msg))
        for h in hooks:
            u.UnhookWindowsHookEx(h)
        u.KillTimer(hwnd, 1)
        u.DestroyWindow(hwnd)

    def _wnd_proc(self, hwnd, msg, wparam, lparam):
        u = _u()
        if msg == WM_PAINT:
            self._paint(hwnd)
            return 0
        if msg == WM_TIMER:
            self._on_timer(hwnd)
            return 0
        if msg == WM_CLOSE:  # only we take it down
            return 0
        return u.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _paint(self, hwnd) -> None:
        from ctypes import wintypes as w

        u, g = _u(), _g()
        ps = PAINTSTRUCT()
        hdc = u.BeginPaint(hwnd, ctypes.byref(ps))
        try:
            rc = w.RECT()
            u.GetClientRect(hwnd, ctypes.byref(rc))
            u.FillRect(hdc, ctypes.byref(rc), g.GetStockObject(BLACK_BRUSH))
            ox, oy = self._origin  # the primary monitor is at (0, 0) in screen coordinates
            main = w.RECT(-ox, -oy, -ox + u.GetSystemMetrics(SM_CXSCREEN), -oy + u.GetSystemMetrics(SM_CYSCREEN))
            g.SetBkMode(hdc, 1)  # TRANSPARENT
            g.SetTextColor(hdc, 0x00A0A0A0)
            u.DrawTextW(hdc, TEXT, -1, ctypes.byref(main), DT_CENTER | DT_VCENTER | DT_SINGLELINE)
        finally:
            u.EndPaint(hwnd, ctypes.byref(ps))

    def _on_timer(self, hwnd) -> None:
        u = _u()
        u.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)  # stay on top
        if self.esc.due(time.monotonic()):
            self.esc.up()
            log.info("privacy curtain: Esc held at the PC; locking")
            self._lock()
            self._reason = "escape"
            u.PostQuitMessage(0)
            return
        if self._reason is None:
            try:
                from . import win

                fg = win.foreground_window()
                if fg and win.window_process(fg).lower().endswith("taskmgr.exe"):
                    log.info("privacy curtain: Task Manager opened at the PC; locking")
                    self._lock()
                    self._reason = "taskmgr"
            except OSError:
                pass

    def _kb_proc(self, code, wparam, lparam):
        u = _u()
        if code >= 0:
            kb = ctypes.cast(lparam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
            if not kb.flags & LLKHF_INJECTED:  # the PC's own keyboard
                if kb.vkCode == VK_ESCAPE:
                    if wparam in (WM_KEYDOWN, WM_SYSKEYDOWN):
                        self.esc.down(time.monotonic())
                    elif wparam in (WM_KEYUP, WM_SYSKEYUP):
                        self.esc.up()
                return 1
        return u.CallNextHookEx(None, code, wparam, lparam)

    def _ms_proc(self, code, wparam, lparam):
        u = _u()
        if code >= 0:
            m = ctypes.cast(lparam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
            if not m.flags & LLMHF_INJECTED:  # the PC's own mouse or touchpad
                return 1
        return u.CallNextHookEx(None, code, wparam, lparam)


def _lock_workstation() -> bool:
    return bool(_u().LockWorkStation())


# ---- ctypes declarations (only touched on Windows) ----
if sys.platform == "win32":
    from ctypes import wintypes as _w

    LRESULT = ctypes.c_ssize_t
    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, _w.HWND, _w.UINT, _w.WPARAM, _w.LPARAM)
    HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, _w.WPARAM, _w.LPARAM)

    class WNDCLASSW(ctypes.Structure):
        _fields_ = [("style", _w.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                    ("cbWndExtra", ctypes.c_int), ("hInstance", _w.HINSTANCE), ("hIcon", _w.HICON),
                    ("hCursor", _w.HANDLE), ("hbrBackground", _w.HBRUSH), ("lpszMenuName", _w.LPCWSTR),
                    ("lpszClassName", _w.LPCWSTR)]

    class PAINTSTRUCT(ctypes.Structure):
        _fields_ = [("hdc", _w.HDC), ("fErase", _w.BOOL), ("rcPaint", _w.RECT), ("fRestore", _w.BOOL),
                    ("fIncUpdate", _w.BOOL), ("rgbReserved", ctypes.c_byte * 32)]

    class KBDLLHOOKSTRUCT(ctypes.Structure):
        _fields_ = [("vkCode", _w.DWORD), ("scanCode", _w.DWORD), ("flags", _w.DWORD), ("time", _w.DWORD),
                    ("dwExtraInfo", ctypes.c_size_t)]

    class MSLLHOOKSTRUCT(ctypes.Structure):
        _fields_ = [("pt", _w.POINT), ("mouseData", _w.DWORD), ("flags", _w.DWORD), ("time", _w.DWORD),
                    ("dwExtraInfo", ctypes.c_size_t)]

_dlls: dict[str, ctypes.CDLL] = {}


def _u():
    if "u" not in _dlls:
        from ctypes import wintypes as w

        u = ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined]
        u.RegisterClassW.argtypes, u.RegisterClassW.restype = [ctypes.c_void_p], w.ATOM
        u.CreateWindowExW.argtypes = [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, ctypes.c_int, ctypes.c_int,
                                      ctypes.c_int, ctypes.c_int, w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID]
        u.CreateWindowExW.restype = w.HWND
        u.DefWindowProcW.argtypes, u.DefWindowProcW.restype = [w.HWND, w.UINT, w.WPARAM, w.LPARAM], LRESULT
        u.CallNextHookEx.argtypes, u.CallNextHookEx.restype = [w.HHOOK, ctypes.c_int, w.WPARAM, w.LPARAM], LRESULT
        u.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, w.HINSTANCE, w.DWORD]
        u.SetWindowsHookExW.restype = w.HHOOK
        u.UnhookWindowsHookEx.argtypes, u.UnhookWindowsHookEx.restype = [w.HHOOK], w.BOOL
        u.SetWindowDisplayAffinity.argtypes, u.SetWindowDisplayAffinity.restype = [w.HWND, w.DWORD], w.BOOL
        u.SetLayeredWindowAttributes.argtypes = [w.HWND, w.COLORREF, w.BYTE, w.DWORD]
        u.SetWindowPos.argtypes = [w.HWND, w.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.UINT]
        u.ShowWindow.argtypes = [w.HWND, ctypes.c_int]
        u.DestroyWindow.argtypes = [w.HWND]
        u.SetTimer.argtypes, u.SetTimer.restype = [w.HWND, ctypes.c_size_t, w.UINT, ctypes.c_void_p], ctypes.c_size_t
        u.KillTimer.argtypes = [w.HWND, ctypes.c_size_t]
        u.GetMessageW.argtypes, u.GetMessageW.restype = [ctypes.c_void_p, w.HWND, w.UINT, w.UINT], w.BOOL
        u.TranslateMessage.argtypes = [ctypes.c_void_p]
        u.DispatchMessageW.argtypes, u.DispatchMessageW.restype = [ctypes.c_void_p], LRESULT
        u.PostThreadMessageW.argtypes = [w.DWORD, w.UINT, w.WPARAM, w.LPARAM]
        u.BeginPaint.argtypes, u.BeginPaint.restype = [w.HWND, ctypes.c_void_p], w.HDC
        u.EndPaint.argtypes = [w.HWND, ctypes.c_void_p]
        u.GetClientRect.argtypes = [w.HWND, ctypes.c_void_p]
        u.FillRect.argtypes = [w.HDC, ctypes.c_void_p, w.HBRUSH]
        u.DrawTextW.argtypes = [w.HDC, w.LPCWSTR, ctypes.c_int, ctypes.c_void_p, w.UINT]
        u.LockWorkStation.restype = w.BOOL
        _dlls["u"] = u
    return _dlls["u"]


def _k():
    if "k" not in _dlls:
        from ctypes import wintypes as w

        k = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
        k.GetModuleHandleW.argtypes, k.GetModuleHandleW.restype = [w.LPCWSTR], w.HMODULE
        _dlls["k"] = k
    return _dlls["k"]


def _g():
    if "g" not in _dlls:
        from ctypes import wintypes as w

        g = ctypes.WinDLL("gdi32", use_last_error=True)  # type: ignore[attr-defined]
        g.GetStockObject.argtypes, g.GetStockObject.restype = [ctypes.c_int], w.HGDIOBJ
        g.SetBkMode.argtypes = [w.HDC, ctypes.c_int]
        g.SetTextColor.argtypes = [w.HDC, w.COLORREF]
        _dlls["g"] = g
    return _dlls["g"]
