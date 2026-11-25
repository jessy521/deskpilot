"""Unlock the Windows PC from the phone (opt-in). See assets/LapwingUnlock.cs for the service itself.

Windows draws the lock screen on a protected desktop only the system can see or type on, so a small Windows
service (compiled from LapwingUnlock.cs by the C# compiler built into Windows) does it. It only accepts
input sealed by the phone with its own unlock key, which this PC's normal programs (the agent included)
never see: the agent just relays sealed boxes and lock-screen frames.

    lapwing-cli unlock enable    one admin prompt: build + install the service, make a key, show its QR code
    lapwing-cli unlock disable   remove the service and the key (the phone's copy becomes useless)
    lapwing-cli unlock status

The QR code holds `lapwing-unlock:1:<device_id>:<secret>`. The phone derives the key with
HKDF-SHA256(secret, info "unlock p2s") and seals each Take control event like every other Lapwing message:
base64(nonce(12) || AES-256-GCM(JSON + "_id" + "_ts") || tag), additional data "<device_id>|unlock".
"""
from __future__ import annotations

import base64
import ctypes
import json
import os
import struct
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from . import e2ee

SERVICE = "LapwingUnlock"
PIPE = r"\\.\pipe\LapwingUnlock"
LINK_PREFIX = "lapwing-unlock:1:"
KEY_INFO, AAD_SUFFIX = "unlock p2s", "|unlock"
CSC = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Microsoft.NET" / "Framework64" / "v4.0.30319" / "csc.exe"
CREATE_NO_WINDOW = 0x08000000

# frame / input replies from the helper (see LapwingUnlock.cs)
OK, NOT_LOCKED, ADMIN_PROMPT, ERROR = 0, 1, 2, 3
INPUT_REPLIES = {0: "done", 1: "rejected (key, replay or stale)", 2: "not locked", 3: "an admin prompt is showing"}


def program_dir() -> Path:
    return Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Lapwing"


def data_dir() -> Path:
    return Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "Lapwing"


# ---------------- the key and the box format (the phone app must match this) ----------------

def make_link(device_id: str, secret: bytes) -> str:
    return f"{LINK_PREFIX}{device_id}:{e2ee.b64ue(secret)}"


def parse_link(link: str) -> tuple[str, bytes]:
    if not link.startswith(LINK_PREFIX):
        raise ValueError("not a Lapwing unlock code")
    device_id, secret = link[len(LINK_PREFIX):].rsplit(":", 1)
    raw = e2ee.b64ud(secret)
    if len(raw) != 32:
        raise ValueError("bad unlock secret")
    return device_id, raw


def derive_key(secret: bytes) -> bytes:
    return e2ee.hkdf(secret, KEY_INFO)


def seal_event(secret: bytes, device_id: str, event: dict) -> str:
    """What the phone sends while the PC is locked (inside its usual sealed Take control message)."""
    body = {**event, "_id": uuid.uuid4().hex, "_ts": int(time.time())}
    box = e2ee.seal(derive_key(secret), json.dumps(body, separators=(",", ":")).encode(),
                    (device_id + AAD_SUFFIX).encode())
    return base64.b64encode(box).decode()


# ---------------- the bridge the screen process uses ----------------

class Bridge:
    """Client of the helper's pipe. Frames come from the grab thread and input from the event loop, so calls
    are serialized. Any pipe error closes it; the next call reconnects."""

    def __init__(self) -> None:
        self._f = None
        self._lock = threading.Lock()

    def _conn(self):
        if self._f is None:
            self._f = open(PIPE, "r+b", buffering=0)  # kept open between calls
        return self._f

    def close(self) -> None:
        with self._lock:
            self._drop()

    def _drop(self) -> None:
        if self._f is not None:
            try:
                self._f.close()
            except OSError:
                pass
        self._f = None

    def _read(self, n: int) -> bytes:
        buf = bytearray()
        while len(buf) < n:
            chunk = self._f.read(n - len(buf))
            if not chunk:
                raise OSError("pipe closed")
            buf += chunk
        return bytes(buf)

    def _call(self, cmd: bytes, payload: bytes = b"") -> bytes | tuple[int, int, int, bytes]:
        f = self._conn()
        f.write(cmd + struct.pack("<i", len(payload)) + payload)
        status = self._read(1)[0]
        if cmd == b"I" or status != OK:
            return status
        w, h = struct.unpack("<ii", self._read(8))
        return status, w, h, self._read(w * h * 4)

    def frame(self) -> tuple[int, int, int, bytes] | int:
        """(OK, width, height, BGRA bytes) while the lock screen shows, else a status (NOT_LOCKED…).
        Raises OSError when the service isn't installed or running."""
        with self._lock:
            try:
                return self._call(b"F")
            except OSError:
                self._drop()
                raise

    def input(self, box: str) -> int:
        with self._lock:
            try:
                return self._call(b"I", box.encode())  # type: ignore[return-value]
            except OSError:
                self._drop()
                raise


def available() -> bool:
    """Whether the unlock helper is listening. Lists the pipe namespace rather than opening the pipe, which
    would use up one of its connections."""
    try:
        return PIPE.rsplit("\\", 1)[1] in os.listdir("\\\\.\\pipe\\")
    except OSError:
        return False


# ---------------- enable / disable (administrator) ----------------

def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())  # type: ignore[attr-defined]
    except (AttributeError, OSError):
        return False


def relaunch_elevated(args: list[str]) -> int:
    """Run this same command again as administrator (the Windows admin prompt). Returns the exit code."""
    import ctypes.wintypes as w

    class SEI(ctypes.Structure):
        _fields_ = [("cbSize", w.DWORD), ("fMask", ctypes.c_ulong), ("hwnd", w.HWND), ("lpVerb", w.LPCWSTR),
                    ("lpFile", w.LPCWSTR), ("lpParameters", w.LPCWSTR), ("lpDirectory", w.LPCWSTR),
                    ("nShow", ctypes.c_int), ("hInstApp", w.HINSTANCE), ("lpIDList", ctypes.c_void_p),
                    ("lpClass", w.LPCWSTR), ("hkeyClass", w.HKEY), ("dwHotKey", w.DWORD), ("hIcon", w.HANDLE),
                    ("hProcess", w.HANDLE)]

    exe, pre = (sys.executable, []) if getattr(sys, "frozen", False) else (sys.executable, ["-m", "deskpilot_agent"])
    # 0x40: give us the process. Hidden console: the elevated side shows its own window (QR code or error).
    sei = SEI(cbSize=ctypes.sizeof(SEI), fMask=0x40, lpVerb="runas", lpFile=exe,
              lpParameters=subprocess.list2cmdline(pre + args), nShow=0)
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)  # type: ignore[attr-defined]
    shell32.ShellExecuteExW.argtypes, shell32.ShellExecuteExW.restype = [ctypes.POINTER(SEI)], w.BOOL
    if not shell32.ShellExecuteExW(ctypes.byref(sei)):
        return 1223  # ERROR_CANCELLED: the user said No (or it couldn't start)
    k = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    k.WaitForSingleObject.argtypes, k.WaitForSingleObject.restype = [w.HANDLE, w.DWORD], w.DWORD
    k.GetExitCodeProcess.argtypes, k.GetExitCodeProcess.restype = [w.HANDLE, ctypes.POINTER(w.DWORD)], w.BOOL
    k.WaitForSingleObject(sei.hProcess, 0xFFFFFFFF)
    code = w.DWORD()
    k.GetExitCodeProcess(sei.hProcess, ctypes.byref(code))
    return code.value


def _run(*cmd: str) -> subprocess.CompletedProcess:
    return subprocess.run(list(cmd), capture_output=True, text=True, creationflags=CREATE_NO_WINDOW)


def service_state() -> str:
    """'running', 'stopped', 'not installed' (or another state name)."""
    r = _run("sc.exe", "query", SERVICE)
    if r.returncode == 1060 or "1060" in r.stdout:
        return "not installed"
    for line in r.stdout.splitlines():
        if "STATE" in line:
            return line.split()[-1].lower()
    return "unknown"


def source_file() -> Path:
    return Path(__file__).with_name("assets") / "LapwingUnlock.cs"


def build_service(out: Path) -> None:
    if not CSC.exists():
        raise RuntimeError(f"the C# compiler that comes with Windows isn't at {CSC}")
    r = _run(str(CSC), "/nologo", "/optimize+", "/target:exe", "/platform:anycpu", f"/out:{out}",
             "/r:System.ServiceProcess.dll", "/r:System.Web.Extensions.dll", str(source_file()))
    if r.returncode != 0:
        raise RuntimeError("couldn't build the unlock service:\n" + (r.stdout + r.stderr).strip())


def remove_service() -> None:
    if service_state() != "not installed":
        _run("sc.exe", "stop", SERVICE)
        for _ in range(20):
            if service_state() in ("stopped", "not installed"):
                break
            time.sleep(0.25)
        _run("sc.exe", "delete", SERVICE)
    _run("taskkill.exe", "/f", "/im", "LapwingUnlock.exe")


def enable(device_id: str) -> str:
    """As administrator: (re)install the service with a new key. Returns the link for the phone."""
    remove_service()  # a new key replaces any old one, so a phone with the old key can't type any more
    prog, data = program_dir(), data_dir()
    prog.mkdir(parents=True, exist_ok=True)
    exe = prog / "LapwingUnlock.exe"
    build_service(exe)
    data.mkdir(parents=True, exist_ok=True)
    # only the system and administrators may read the key (and the log)
    r = _run("icacls.exe", str(data), "/inheritance:r", "/grant:r", "*S-1-5-18:(OI)(CI)F",
             "/grant:r", "*S-1-5-32-544:(OI)(CI)F")
    if r.returncode != 0:
        raise RuntimeError("couldn't protect the key folder: " + (r.stdout + r.stderr).strip())
    secret = os.urandom(32)
    (data / "unlock.key").write_text(json.dumps({"device_id": device_id,
                                                 "key": base64.b64encode(derive_key(secret)).decode()}))
    r = _run("sc.exe", "create", SERVICE, "binPath=", f'"{exe}"', "start=", "auto",
             "DisplayName=", "Lapwing unlock helper")
    if r.returncode != 0:
        raise RuntimeError("couldn't install the service: " + (r.stdout + r.stderr).strip())
    _run("sc.exe", "description", SERVICE, "Lets your paired phone see and type on the lock screen to unlock "
         "this PC (you type the PIN). Remove it from the Lapwing tray menu.")
    _run("sc.exe", "failure", SERVICE, "reset=", "86400", "actions=", "restart/5000/restart/5000/restart/60000")
    r = _run("sc.exe", "start", SERVICE)
    if r.returncode != 0 and "1056" not in r.stdout:  # 1056: already running
        raise RuntimeError("couldn't start the service: " + (r.stdout + r.stderr).strip())
    return make_link(device_id, secret)


def disable() -> None:
    remove_service()
    for p in (data_dir() / "unlock.key", program_dir() / "LapwingUnlock.exe"):
        try:
            p.unlink(missing_ok=True)
        except OSError:
            pass


def show_link(link: str) -> None:
    """The QR code for the phone, in a small window (this runs as administrator)."""
    import tkinter as tk

    import segno

    root = tk.Tk()
    root.title("Lapwing: unlock from your phone")
    root.resizable(False, False)
    tk.Label(root, text="Allow unlocking from your phone", font=("Segoe UI", 15, "bold")).pack(padx=24, pady=(20, 8))
    png = segno.make(link, error="m").png_data_uri(scale=6, border=2)
    photo = tk.PhotoImage(data=base64.b64decode(png.split(",", 1)[1]))
    tk.Label(root, image=photo).pack(padx=24)
    tk.Label(root, wraplength=340, justify="center", font=("Segoe UI", 10), text=(
        "In the Lapwing app, open this PC, tap ⋯ → Unlock from phone, and scan this code.\n\n"
        "Only your phone can then type on this PC's lock screen. You type your PIN yourself; "
        "Lapwing never stores it. Close this window when you've scanned it.")).pack(padx=24, pady=12)
    tk.Button(root, text="Done", command=root.destroy, width=12).pack(pady=(0, 18))
    root.attributes("-topmost", True)
    root.mainloop()


def _tell(msg: str, dialogs: bool, error: bool = False) -> None:
    """Print, and when run from the tray (no visible console) show it in a dialog too."""
    print(msg, flush=True)
    if not dialogs:
        return
    try:
        import tkinter as tk
        from tkinter import messagebox

        root = tk.Tk()
        root.withdraw()
        (messagebox.showerror if error else messagebox.showinfo)("Lapwing", msg, parent=root)
        root.destroy()
    except Exception:  # no display (e.g. over SSH): the printed message is enough
        pass


def cli(action: str, print_only: bool = False, dialogs: bool = False) -> int:
    """`dialogs`: started from the tray (it passes --dialogs): show messages and the QR code in windows.
    From a terminal: print messages; `enable` still shows the QR window unless --print."""
    from .config import Settings

    if sys.platform != "win32":
        print("Unlocking from the phone is only needed on Windows (on a Mac, Take control types on the lock "
              "screen already).")
        return 1
    if action == "status":
        print(f"service: {service_state()}\nlistening: {available()}")
        return 0
    if action == "disable" and service_state() == "not installed" and \
            not (program_dir() / "LapwingUnlock.exe").exists():
        print("Unlocking from the phone is already off.")
        return 0  # nothing to remove: don't ask for admin (e.g. when Lapwing is uninstalled)
    if not is_admin():
        args = ["unlock", action] + (["--print"] if print_only else []) + (["--dialogs"] if dialogs else [])
        code = relaunch_elevated(args)
        if code == 1223:
            print("Cancelled: Windows asks for an administrator's OK to change this.")
        return code
    try:
        if action == "disable":
            disable()
            _tell("Unlocking from the phone is off; the service and its key are removed.", dialogs)
            return 0
        s = Settings.load()
        if not s.device_id:
            _tell("Pair a phone first (Lapwing menu → Pair a phone).", dialogs, error=True)
            return 1
        link = enable(s.device_id)
    except (RuntimeError, OSError) as e:
        _tell(f"Couldn't change unlocking from the phone:\n{e}", dialogs, error=True)
        return 1
    if print_only:
        print(link, flush=True)
    else:
        show_link(link)
    return 0
