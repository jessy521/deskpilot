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
        _dlls["user32"] = u
    return _dlls["user32"]


def _kernel32():
    if "kernel32" not in _dlls:
        from ctypes import wintypes as w

        k = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
        k.SetThreadExecutionState.argtypes, k.SetThreadExecutionState.restype = [w.DWORD], w.DWORD
        _dlls["kernel32"] = k
    return _dlls["kernel32"]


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


def type_text(s: str) -> None:
    """Unicode typing, independent of the keyboard layout (one UTF-16 unit per event)."""
    units = s.encode("utf-16-le")
    events = []
    for i in range(0, len(units), 2):
        code = int.from_bytes(units[i:i + 2], "little")
        events += [_key(scan=code, unicode=True), _key(scan=code, unicode=True, up=True)]
    for i in range(0, len(events), 64):
        _send(*events[i:i + 64])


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
