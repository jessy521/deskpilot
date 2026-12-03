"""Windows system calls the agent needs (lock, wake, lock state, brightness, keep awake).

Plain ctypes / PowerShell, so there's nothing extra to install. Every function is safe to import on other
systems; they're only called on Windows.
"""
from __future__ import annotations

import ctypes
import os
import subprocess

# SetThreadExecutionState flags
ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
ES_DISPLAY_REQUIRED = 0x00000002
DESKTOP_SWITCHDESKTOP = 0x0100
CREATE_NO_WINDOW = 0x08000000  # don't flash a console window when running PowerShell


_dlls: dict[str, ctypes.CDLL] = {}


def _user32():
    """user32 with every function we call declared. Without argtypes/restype, ctypes treats handles and
    pointers as 32-bit ints, which corrupts them on 64-bit Windows and can crash the process silently."""
    if "user32" not in _dlls:
        from ctypes import wintypes as w

        u = ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined]
        u.LockWorkStation.argtypes, u.LockWorkStation.restype = [], w.BOOL
        u.OpenInputDesktop.argtypes, u.OpenInputDesktop.restype = [w.DWORD, w.BOOL, w.DWORD], w.HANDLE
        u.CloseDesktop.argtypes, u.CloseDesktop.restype = [w.HANDLE], w.BOOL
        u.SendInput.argtypes, u.SendInput.restype = [w.UINT, ctypes.c_void_p, ctypes.c_int], w.UINT
        u.SetCursorPos.argtypes, u.SetCursorPos.restype = [ctypes.c_int, ctypes.c_int], w.BOOL
        u.SetProcessDPIAware.argtypes, u.SetProcessDPIAware.restype = [], w.BOOL
        u.IsIconic.argtypes, u.IsIconic.restype = [w.HWND], w.BOOL
        u.ShowWindow.argtypes, u.ShowWindow.restype = [w.HWND, ctypes.c_int], w.BOOL
        u.GetForegroundWindow.argtypes, u.GetForegroundWindow.restype = [], w.HWND
        u.SetForegroundWindow.argtypes, u.SetForegroundWindow.restype = [w.HWND], w.BOOL
        u.BringWindowToTop.argtypes, u.BringWindowToTop.restype = [w.HWND], w.BOOL
        u.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
        u.GetWindowThreadProcessId.restype = w.DWORD
        u.AttachThreadInput.argtypes, u.AttachThreadInput.restype = [w.DWORD, w.DWORD, w.BOOL], w.BOOL
        u.GetAncestor.argtypes, u.GetAncestor.restype = [w.HWND, w.UINT], w.HWND
        u.OpenClipboard.argtypes, u.OpenClipboard.restype = [w.HWND], w.BOOL
        u.CloseClipboard.argtypes, u.CloseClipboard.restype = [], w.BOOL
        u.EmptyClipboard.argtypes, u.EmptyClipboard.restype = [], w.BOOL
        u.IsClipboardFormatAvailable.argtypes, u.IsClipboardFormatAvailable.restype = [w.UINT], w.BOOL
        u.GetClipboardData.argtypes, u.GetClipboardData.restype = [w.UINT], w.HANDLE
        u.SetClipboardData.argtypes, u.SetClipboardData.restype = [w.UINT, w.HANDLE], w.HANDLE
        u.RegisterClipboardFormatW.argtypes, u.RegisterClipboardFormatW.restype = [w.LPCWSTR], w.UINT
        _dlls["user32"] = u
    return _dlls["user32"]


def _kernel32():
    if "kernel32" not in _dlls:
        from ctypes import wintypes as w

        k = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
        k.SetThreadExecutionState.argtypes, k.SetThreadExecutionState.restype = [w.DWORD], w.DWORD
        k.OpenProcess.argtypes, k.OpenProcess.restype = [w.DWORD, w.BOOL, w.DWORD], w.HANDLE
        k.CloseHandle.argtypes, k.CloseHandle.restype = [w.HANDLE], w.BOOL
        k.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)]
        k.QueryFullProcessImageNameW.restype = w.BOOL
        k.GetCurrentThreadId.argtypes, k.GetCurrentThreadId.restype = [], w.DWORD
        k.GlobalAlloc.argtypes, k.GlobalAlloc.restype = [w.UINT, ctypes.c_size_t], w.HGLOBAL
        k.GlobalFree.argtypes, k.GlobalFree.restype = [w.HGLOBAL], w.HGLOBAL
        k.GlobalLock.argtypes, k.GlobalLock.restype = [w.HGLOBAL], ctypes.c_void_p
        k.GlobalUnlock.argtypes, k.GlobalUnlock.restype = [w.HGLOBAL], w.BOOL
        _dlls["kernel32"] = k
    return _dlls["kernel32"]


def _advapi32():
    if "advapi32" not in _dlls:
        from ctypes import wintypes as w

        a = ctypes.WinDLL("advapi32", use_last_error=True)  # type: ignore[attr-defined]
        a.OpenProcessToken.argtypes = [w.HANDLE, w.DWORD, ctypes.POINTER(w.HANDLE)]
        a.OpenProcessToken.restype = w.BOOL
        a.GetTokenInformation.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD, ctypes.POINTER(w.DWORD)]
        a.GetTokenInformation.restype = w.BOOL
        _dlls["advapi32"] = a
    return _dlls["advapi32"]


PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
TOKEN_QUERY, TOKEN_ELEVATION = 0x0008, 20
SW_RESTORE = 9


def process_name(pid: int) -> str:
    """'C:\\Windows\\notepad.exe' → 'notepad' ('' if the process can't be opened)."""
    from ctypes import wintypes as w

    k = _kernel32()
    h = k.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return ""
    try:
        buf, size = ctypes.create_unicode_buffer(1024), w.DWORD(1024)
        if not k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return ""
        name = buf.value.rsplit("\\", 1)[-1]
        return name[:-4] if name.lower().endswith(".exe") else name
    finally:
        k.CloseHandle(h)


def is_elevated_window(pid: int) -> bool:
    """Whether that process runs as administrator (a normal app can't read or drive its windows)."""
    from ctypes import wintypes as w

    k, a = _kernel32(), _advapi32()
    h = k.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return False
    token = w.HANDLE()
    try:
        if not a.OpenProcessToken(h, TOKEN_QUERY, ctypes.byref(token)):
            return True  # access denied: it's more privileged than us
        elevated, size = w.DWORD(), w.DWORD()
        ok = a.GetTokenInformation(token, TOKEN_ELEVATION, ctypes.byref(elevated), ctypes.sizeof(elevated),
                                   ctypes.byref(size))
        k.CloseHandle(token)
        return bool(ok and elevated.value)
    finally:
        k.CloseHandle(h)


GA_ROOT = 2
# Shell pop-ups (Search, Start, notifications, quick settings) hold the focus and make Windows refuse to
# bring any other window forward until they close.
SHELL_POPUPS = {"searchhost", "searchapp", "startmenuexperiencehost", "shellexperiencehost"}


def foreground_window() -> int:
    """The top-level window in front (0 if none)."""
    u = _user32()
    fg = u.GetForegroundWindow()
    return int((u.GetAncestor(fg, GA_ROOT) if fg else 0) or fg or 0)


def window_process(hwnd: int) -> str:
    from ctypes import wintypes as w

    pid = w.DWORD()
    _user32().GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return process_name(pid.value)


def bring_to_front(hwnd: int) -> bool:
    """Restore and focus a window; True only if it really is in front afterwards. Windows only lets the app
    the user is using change the foreground window, so briefly share input with that app's thread (the usual
    way automation tools do it), after closing a shell pop-up that would block it."""
    import time

    u, k = _user32(), _kernel32()
    if u.IsIconic(hwnd):
        u.ShowWindow(hwnd, SW_RESTORE)
    for _ in range(2):
        fg = foreground_window()
        if fg == hwnd:
            return True
        if fg and window_process(fg).lower() in SHELL_POPUPS:
            press("escape", [])  # goes to the pop-up, which closes
            time.sleep(0.3)
            fg = foreground_window()
        me, theirs = k.GetCurrentThreadId(), u.GetWindowThreadProcessId(fg, None) if fg else 0
        attached = bool(theirs and theirs != me and u.AttachThreadInput(me, theirs, True))
        try:
            u.BringWindowToTop(hwnd)
            u.SetForegroundWindow(hwnd)
        finally:
            if attached:
                u.AttachThreadInput(me, theirs, False)
        time.sleep(0.15)
    return foreground_window() == hwnd


def lock() -> bool:
    """Lock the session (same as Win+L). Returns whether Windows accepted the request."""
    return bool(_user32().LockWorkStation())


def is_locked() -> bool | None:
    """While the lock screen is up, the input desktop is the secure desktop and can't be opened."""
    try:
        u = _user32()
        desk = u.OpenInputDesktop(0, False, DESKTOP_SWITCHDESKTOP)
        if not desk:
            return True
        u.CloseDesktop(desk)
        return False
    except (AttributeError, OSError):
        return None


class _MouseInput(ctypes.Structure):
    _fields_ = [("dx", ctypes.c_long), ("dy", ctypes.c_long), ("mouseData", ctypes.c_long),
                ("dwFlags", ctypes.c_ulong), ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.c_size_t)]


class _KeybdInput(ctypes.Structure):
    _fields_ = [("wVk", ctypes.c_ushort), ("wScan", ctypes.c_ushort), ("dwFlags", ctypes.c_ulong),
                ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.c_size_t)]


class _Input(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("mi", _MouseInput), ("ki", _KeybdInput), ("_pad", ctypes.c_byte * 32)]

    _anonymous_ = ("u",)
    _fields_ = [("type", ctypes.c_ulong), ("u", _U)]


INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
MOUSEEVENTF = {"move": 0x0001, "left_down": 0x0002, "left_up": 0x0004, "right_down": 0x0008, "right_up": 0x0010,
               "wheel": 0x0800, "hwheel": 0x1000}
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 0x0001, 0x0002, 0x0004
# virtual-key codes for the key names the phone sends (see stream/control.py KEYCODES)
VK: dict[str, int] = {
    "enter": 0x0D, "tab": 0x09, "space": 0x20, "backspace": 0x08, "escape": 0x1B, "delete": 0x2E,
    "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "=": 0xBB, "-": 0xBD, "]": 0xDD, "[": 0xDB, "'": 0xDE, ";": 0xBA, "\\": 0xDC, ",": 0xBC, "/": 0xBF,
    ".": 0xBE, "`": 0xC0,
    **{c: ord(c.upper()) for c in "abcdefghijklmnopqrstuvwxyz0123456789"},
    **{f"f{i}": 0x6F + i for i in range(1, 13)},  # VK_F1 = 0x70 … VK_F12 = 0x7B
}
# The phone's "cmd" is the Mac's shortcut key; Windows shortcuts use Ctrl (Cmd+C on a Mac = Ctrl+C here)
VK_MODS = {"cmd": 0x11, "ctrl": 0x11, "shift": 0x10, "alt": 0x12}


def _send(*inputs: _Input) -> None:
    arr = (_Input * len(inputs))(*inputs)
    _user32().SendInput(len(inputs), ctypes.byref(arr), ctypes.sizeof(_Input))


def _mouse(flag: str, data: int = 0) -> _Input:
    i = _Input(type=INPUT_MOUSE)
    i.mi.dwFlags = MOUSEEVENTF[flag]
    i.mi.mouseData = data
    return i


def _key(vk: int = 0, up: bool = False, scan: int = 0, unicode: bool = False, extended: bool = False) -> _Input:
    i = _Input(type=INPUT_KEYBOARD)
    i.ki.wVk, i.ki.wScan = vk, scan
    i.ki.dwFlags = ((KEYEVENTF_KEYUP if up else 0) | (KEYEVENTF_UNICODE if unicode else 0)
                    | (KEYEVENTF_EXTENDEDKEY if extended else 0))
    return i


def cursor_to(x: float, y: float) -> None:
    """Global screen pixels (the process is DPI aware via mss, so these match the captured frame)."""
    _user32().SetCursorPos(round(x), round(y))


def mouse_button(button: str, down: bool) -> None:
    _send(_mouse(f"{button}_{'down' if down else 'up'}"))


def click(button: str) -> None:
    _send(_mouse(f"{button}_down"), _mouse(f"{button}_up"))


def scroll(dx: int, dy: int) -> None:
    """Pixels from the phone → wheel units (120 per notch; ~40 px feels like one notch)."""
    events = []
    if dy:
        events.append(_mouse("wheel", int(dy * 3)))
    if dx:
        events.append(_mouse("hwheel", int(-dx * 3)))
    if events:
        _send(*events)


TYPE_GAP_S = 0.03


def type_text(s: str, gap: float = TYPE_GAP_S) -> None:
    """Unicode typing, independent of the keyboard layout (one UTF-16 unit per event); line breaks and tabs
    are real Enter/Tab presses (apps ignore them as characters). Paced: apps that read typed characters
    asynchronously (Windows 11 Notepad, for one) turn a fast burst into repeats of later characters
    ("Lapwing" → "iiiiing"); 30 ms apart was exact in testing. Blocks for about len(s) * gap."""
    import time

    first = True
    for ch in s.replace("\r\n", "\n").replace("\r", "\n"):
        b = ch.encode("utf-16-le")
        for i in range(0, len(b), 2):
            if gap and not first:
                time.sleep(gap)
            first = False
            if ch in ("\n", "\t"):
                press("enter" if ch == "\n" else "tab", [])
                continue
            code = int.from_bytes(b[i:i + 2], "little")
            _send(_key(scan=code, unicode=True), _key(scan=code, unicode=True, up=True))


CF_UNICODETEXT, GMEM_MOVEABLE = 13, 0x0002


def _open_clipboard() -> bool:
    import time

    for _ in range(10):  # another app may be holding it for a moment
        if _user32().OpenClipboard(None):
            return True
        time.sleep(0.05)
    return False


def clipboard_text() -> str | None:
    """The clipboard's text, or None if it holds no text (or can't be opened)."""
    u, k = _user32(), _kernel32()
    if not u.IsClipboardFormatAvailable(CF_UNICODETEXT) or not _open_clipboard():
        return None
    try:
        h = u.GetClipboardData(CF_UNICODETEXT)
        p = k.GlobalLock(h) if h else None
        if not p:
            return None
        try:
            return ctypes.wstring_at(p)
        finally:
            k.GlobalUnlock(h)
    finally:
        u.CloseClipboard()


# formats password managers (1Password, Bitwarden, KeePass…) add to mark a copied secret: clipboard
# history and sync tools are asked to leave it alone
SECRET_FORMATS = ("ExcludeClipboardContentFromMonitorProcessing", "Clipboard Viewer Ignore")


def clipboard_is_secret() -> bool:
    u = _user32()
    return any(u.IsClipboardFormatAvailable(f) for f in map(u.RegisterClipboardFormatW, SECRET_FORMATS) if f)


def set_clipboard_text(s: str) -> bool:
    u, k = _user32(), _kernel32()
    data = s.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-16-le") + b"\0\0"
    h = k.GlobalAlloc(GMEM_MOVEABLE, len(data))
    if not h:
        return False
    p = k.GlobalLock(h)
    if not p:
        k.GlobalFree(h)
        return False
    ctypes.memmove(p, data, len(data))
    k.GlobalUnlock(h)
    if not _open_clipboard():
        k.GlobalFree(h)
        return False
    try:
        u.EmptyClipboard()
        if not u.SetClipboardData(CF_UNICODETEXT, h):  # on success the clipboard owns h
            k.GlobalFree(h)
            return False
        return True
    finally:
        u.CloseClipboard()


def paste_text(s: str) -> bool:
    """Paste `s` with Ctrl+V, then put the user's clipboard text back. For long or multi-line text (code):
    instant, keeps line breaks, and editors don't re-indent it. False if the clipboard couldn't be used."""
    import time

    before = clipboard_text()
    if not set_clipboard_text(s):
        return False
    press("v", ["ctrl"])
    time.sleep(0.5)  # apps read the clipboard after the keypress; don't swap it back too early
    if before is not None:
        set_clipboard_text(before)
    return True


def press(name: str, mods: list[str]) -> bool:
    vk = VK.get(name)
    if vk is None:
        return False
    held = list(dict.fromkeys(VK_MODS[m] for m in mods if m in VK_MODS))  # cmd and ctrl are both Ctrl
    _send(*[_key(m) for m in held], _key(vk), _key(vk, up=True), *[_key(m, up=True) for m in reversed(held)])
    return True


def wake_display() -> None:
    """Turn the display on: tell Windows the display is needed, and nudge the mouse by zero pixels (an
    input event is what actually wakes a screen that has gone dark). Never unlocks anything."""
    _kernel32().SetThreadExecutionState(ES_DISPLAY_REQUIRED)
    _send(_mouse("move"))  # 0,0: no visible movement


def keep_awake(on: bool) -> None:
    """Stop (or allow) idle sleep while the agent runs, like `caffeinate -i`. The display may still sleep.
    Applies to the calling thread, so call it from the thread that stays alive (the main thread)."""
    flags = ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if on else 0)
    _kernel32().SetThreadExecutionState(flags)


def powershell(script: str, timeout: float = 15) -> tuple[int, str]:
    try:
        p = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                           capture_output=True, text=True, timeout=timeout, creationflags=CREATE_NO_WINDOW)
    except (OSError, subprocess.SubprocessError) as e:
        return 1, str(e)
    return p.returncode, (p.stdout or p.stderr).strip()


def get_brightness() -> int | None:
    """Built-in laptop screens report brightness over WMI; external monitors usually don't."""
    code, out = powershell("(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness "
                           "-ErrorAction Stop | Select-Object -First 1).CurrentBrightness")
    return int(out) if code == 0 and out.strip().isdigit() else None


def set_brightness(percent: int) -> int | None:
    p = max(0, min(100, int(percent)))
    code, _ = powershell("Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods "
                         f"-ErrorAction Stop | Invoke-CimMethod -MethodName WmiSetBrightness "
                         f"-Arguments @{{Timeout=1; Brightness={p}}} | Out-Null")
    return get_brightness() if code == 0 else None


def trust_bundled_certs() -> None:
    """Also trust certifi's root certificates for HTTPS and WebSocket connections.

    A fresh Windows keeps only a few roots and downloads the rest the first time Edge or Windows' own
    networking needs one. Python's ssl and LiveKit's networking only read the store, so they reject
    certificates from roots Windows hasn't fetched yet (e.g. LiveKit Cloud's Sectigo/USERTrust) with
    "unable to get local issuer certificate" / "UnknownIssuer". Both also load the file named by
    SSL_CERT_FILE; Python still trusts the Windows store too (company or antivirus certificates keep
    working). A value the user has set is left alone.
    """
    if os.environ.get("SSL_CERT_FILE"):
        return
    try:
        import certifi
    except ImportError:
        return
    os.environ["SSL_CERT_FILE"] = certifi.where()


def dpi_aware() -> None:
    """Work in real pixels, so screen capture and pointer positions agree on scaled (125 %, 150 %) displays."""
    try:
        shcore = ctypes.WinDLL("shcore")  # type: ignore[attr-defined]
        shcore.SetProcessDpiAwareness.argtypes, shcore.SetProcessDpiAwareness.restype = [ctypes.c_int], ctypes.c_long
        shcore.SetProcessDpiAwareness(2)  # per-monitor aware
    except (AttributeError, OSError):
        try:
            _user32().SetProcessDPIAware()
        except (AttributeError, OSError):
            pass
