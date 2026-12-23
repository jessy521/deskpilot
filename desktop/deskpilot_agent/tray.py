"""Windows tray app: the icon by the clock, like the Mac menu bar app (macos/main.swift).

It runs the agent (`lapwing-cli run`) as a hidden child process, saves its output to ~/.deskpilot/agent.log,
and reads its status from the agent's own log lines. The menu offers: pair or disconnect the phone, set up
AI keys, pause, open the log or settings folder, start at login, and quit. The agent is restarted if it
stops, with a growing delay.

Threads: Tk (the pairing window, dialogs) owns the main thread; the tray icon runs on its own thread; each
child process has a reader thread. Everything that touches Tk goes through `self.ui` (a queue the Tk thread
drains), and the tray menu is rebuilt from the current state whenever it changes.
"""
from __future__ import annotations

import base64
import json
import logging
import os
import queue
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

from .config import HOME

log = logging.getLogger(__name__)

LOG = HOME / "agent.log"
MAX_LOG_BYTES = 5 * 1024 * 1024
CREATE_NO_WINDOW, CREATE_NEW_CONSOLE = 0x08000000, 0x00000010
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_NAME = "Lapwing"
COLORS = {"ok": (34, 197, 94), "busy": (245, 158, 11), "off": (156, 163, 175), "live": (59, 130, 246),
          "guest": (239, 68, 68)}


def panel_exe() -> Path | None:
    """The desktop panel (Electron) the installer puts next to Lapwing.exe, if it's there."""
    if not getattr(sys, "frozen", False):
        return None
    exe = Path(sys.executable).parent / "panel" / "LapwingPanel.exe"
    return exe if exe.exists() else None


def cli_command() -> list[str]:
    """How to run the command-line agent: lapwing-cli.exe next to Lapwing.exe when installed, else Python."""
    if getattr(sys, "frozen", False):
        return [str(Path(sys.executable).with_name("lapwing-cli.exe"))]
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":  # no console: `setup` in a new console window couldn't read or print
        exe = exe.with_name("python.exe")
    return [str(exe), "-m", "deskpilot_agent"]


class Status:
    """What the agent is doing, read from its log lines (the same lines the Mac app reads)."""

    def __init__(self) -> None:
        self.state = "Starting…"
        self.connected = False
        self.phone: str | None = None  # the paired phone's name
        self.phone_open = False
        self.streaming = False
        self.controlled = False
        self.needs_pairing = False
        self.needs_keys = False
        self.keys_fatal = False
        self.removed = False
        self.guests: list[str] = []  # invites (guests.py): who is watching now

    def parse(self, line: str) -> bool:
        """Update from one log line; True if anything shown changed."""
        before = {**vars(self), "guests": list(self.guests)}
        if "guest watching: " in line:
            name = line.split("guest watching: ", 1)[1].strip()
            if name not in self.guests:
                self.guests.append(name)
        elif "guest left: " in line:
            name = line.split("guest left: ", 1)[1].rsplit(" (", 1)[0].strip()
            self.guests = [g for g in self.guests if g != name]
        elif "paired phones: " in line:
            name = line.split("paired phones: ", 1)[1].strip()
            self.phone = None if name == "none yet" else name
        elif "phone connected: " in line:
            self.phone_open = True
        elif "phone disconnected: " in line:
            self.phone_open = False
        elif "remote control: on" in line:
            self.controlled = True
        elif "remote control: off" in line:
            self.controlled = False
        elif "screen stream: connected" in line:
            self.streaming = True
        elif "screen stream: stopped" in line:
            self.streaming = self.controlled = False
        elif "ws_client: connected to" in line:
            self.connected, self.state = True, "Connected"
        elif "connection lost" in line or "reconnecting in" in line:
            self.connected = self.streaming = self.phone_open = False
            self.state = "Reconnecting…"
        elif "Not paired" in line:
            self.phone, self.phone_open, self.needs_pairing = None, False, True
            self.removed = "removed from your account" in line
            self.state = "Removed on your phone: pair again" if self.removed else "Not paired: pair a phone"
        elif "No usable LLM provider" in line or "no AI model is set up" in line:
            self.needs_keys = True
            self.keys_fatal = "No usable LLM provider" in line  # the agent stopped (vs runs, chat just can't work)
            self.state = "Needs AI keys: choose Set up AI keys"
        return vars(self) != before

    def stopped(self) -> None:
        self.connected = self.phone_open = self.streaming = self.controlled = False
        self.guests = []

    @property
    def color(self) -> str:
        if self.guests:
            return "guest"
        if self.controlled or self.streaming:
            return "live"
        if self.connected:
            return "ok"
        return "off" if self.needs_pairing or self.needs_keys or self.state.startswith(("Paused", "Stopped")) \
            else "busy"


class AgentProcess:
    """Runs `lapwing-cli run`, logs its output, restarts it when it stops (unless paused or quitting)."""

    def __init__(self, status: Status, changed: Callable[[], None], cli: list[str] | None = None):
        self.status, self.changed = status, changed
        self.cli = cli or cli_command()
        self.proc: subprocess.Popen | None = None
        self.paused = self.quitting = False
        self.delay = 2.0
        self._lock = threading.Lock()

    @property
    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def start(self) -> None:
        with self._lock:
            if self.running or self.quitting:
                return
            _rotate(LOG)
            env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}
            try:
                self.proc = subprocess.Popen([*self.cli, "run"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                             stdin=subprocess.DEVNULL, env=env, cwd=str(Path.home()),
                                             creationflags=CREATE_NO_WINDOW)
            except OSError as e:
                self.status.state = f"Couldn't start: {e}"
                self.changed()
                return
            _write_pid(self.proc.pid)
            self.status.state = "Connecting…"
            self.status.needs_keys = self.status.needs_pairing = False
            self.changed()
            threading.Thread(target=self._read, args=(self.proc,), daemon=True, name="agent-output").start()

    def _read(self, proc: subprocess.Popen) -> None:
        assert proc.stdout is not None
        with open(LOG, "ab") as out:
            for raw in proc.stdout:
                out.write(raw)
                out.flush()
                line = raw.decode("utf-8", "replace")
                if self.status.parse(line):
                    if "ws_client: connected to" in line:
                        self.delay = 2.0
                    self.changed()
        code = proc.wait()
        self.status.stopped()
        if self.quitting:
            return
        if self.paused:
            self.status.state = "Paused"
        elif self.status.keys_fatal or self.status.needs_pairing:
            pass  # waiting for the user; restarting wouldn't help
        else:
            self.status.state = f"Stopped (exit {code}): restarting…"
            threading.Timer(self.delay, self.start).start()
            self.delay = min(self.delay * 2, 60)
        self.changed()

    def stop(self, wait: float = 5) -> None:
        p = self.proc
        if p is None or p.poll() is not None:
            return
        p.terminate()  # TerminateProcess; its screen process sees its stdin close and exits too
        try:
            p.wait(wait)
        except subprocess.TimeoutExpired:
            p.kill()

    def restart(self) -> None:
        self.paused = False
        self.stop()
        self.delay = 2.0
        self.start()


def _write_pid(pid: int) -> None:
    """For the desktop panel: which process is the agent (much faster than searching command lines)."""
    from .panel_api import AGENT_PID

    try:
        (HOME / AGENT_PID).write_text(str(pid))
    except OSError:
        log.exception("tray: couldn't write the agent pid")


def _rotate(path: Path) -> None:
    try:
        if path.stat().st_size > MAX_LOG_BYTES:
            old = path.with_suffix(".log.1")
            old.unlink(missing_ok=True)
            path.rename(old)
    except OSError:
        pass


# ---------------- start at login (per user, no admin) ----------------

def login_enabled() -> bool:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, APP_NAME)
        return True
    except OSError:
        return False


def set_login(on: bool) -> None:
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, APP_NAME, 0, winreg.REG_SZ, f'"{sys.executable}"')
        else:
            try:
                winreg.DeleteValue(k, APP_NAME)
            except FileNotFoundError:
                pass


# ---------------- the icon ----------------

def icon_image(color: str):
    """The app icon with a status dot (green connected, amber connecting, grey off, blue watched/controlled)."""
    from PIL import Image, ImageDraw

    base = Image.open(Path(__file__).with_name("assets") / "lapwing.png").convert("RGBA").resize((64, 64))
    d = ImageDraw.Draw(base)
    d.ellipse((38, 38, 63, 63), fill=(255, 255, 255, 255))
    d.ellipse((42, 42, 59, 59), fill=(*COLORS[color], 255))
    return base


# ---------------- the app ----------------

def tray_icon_class():
    """pystray's Windows icon, but a left click opens the menu too (pystray only does that on a right
    click), like clicking Lapwing in the Mac menu bar."""
    import pystray

    base = pystray.Icon

    class Icon(base):  # type: ignore[misc, valid-type]
        def _on_notify(self, wparam, lparam):
            from pystray._util import win32

            if lparam == win32.WM_LBUTTONUP:
                lparam = win32.WM_RBUTTONUP
            return super()._on_notify(wparam, lparam)

    return Icon


class TrayApp:
    def __init__(self) -> None:
        import tkinter as tk

        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title("Lapwing")
        self.ui: queue.Queue[Callable[[], None]] = queue.Queue()
        self.status = Status()
        self.agent = AgentProcess(self.status, self._changed)
        self.icon = None
        self.pairing: PairWindow | None = None
        self.prompted = False  # opened pairing/keys once on our own; after that only when asked
        self.guest_bar: GuestBar | None = None

    # tray thread / reader threads → Tk thread
    def later(self, fn: Callable[[], None]) -> None:
        self.ui.put(fn)

    def _drain(self) -> None:
        while True:
            try:
                fn = self.ui.get_nowait()
            except queue.Empty:
                break
            try:
                fn()
            except Exception:  # one bad UI action mustn't end the app
                log.exception("tray: UI action failed")
        self._restart_requested()
        self.root.after(150, self._drain)

    def _restart_requested(self) -> None:
        """The panel saved new models, keys or settings and asks for an agent restart."""
        from .panel_api import RESTART_REQUEST

        req = HOME / RESTART_REQUEST
        try:
            req.unlink()
        except FileNotFoundError:
            return
        except OSError:
            log.exception("tray: couldn't clear the restart request")
            return
        threading.Thread(target=self.agent.restart, daemon=True).start()

    def _changed(self) -> None:
        if self.icon is not None:
            self.icon.icon = icon_image(self.status.color)
            self.icon.title = f"Lapwing: {self.status.state}"
            self.icon.update_menu()
        self.later(self._show_guests)
        wants = (self.status.needs_pairing and not self.status.removed) or self.status.needs_keys
        if not self.prompted and wants:
            self.prompted = True  # first run: walk the user straight into what's missing
            self.later(self.setup_keys if self.status.needs_keys else self.show_pairing)

    def _show_guests(self) -> None:
        if self.guest_bar is None:
            self.guest_bar = GuestBar(self.root, stop_guests)
        self.guest_bar.show(list(self.status.guests))

    def _menu(self):
        import pystray

        s = self.status
        item, sep = pystray.MenuItem, pystray.Menu.SEPARATOR
        phone = (f"Phone: {s.phone} · connected now" if s.phone_open and s.connected
                 else f"Phone: {s.phone} · paired (app not open)")
        live = "Your phone is controlling this PC" if s.controlled else "Your phone is watching the screen"
        return pystray.Menu(
            item(lambda _i: s.state, None, enabled=False),
            item(lambda _i: phone, None, enabled=False, visible=lambda _i: bool(s.phone)),
            item(lambda _i: live, None, enabled=False, visible=lambda _i: s.streaming or s.controlled),
            item(lambda _i: f"Stop {', '.join(s.guests)} watching", lambda: stop_guests(),
                 visible=lambda _i: bool(s.guests)),
            sep,
            item(lambda _i: f"Disconnect {s.phone}…" if s.phone else "Pair a phone…",
                 lambda: self.later(self.pair_or_disconnect)),
            item("Open Lapwing panel", lambda: self.later(self.open_panel), default=True,
                 visible=lambda _i: panel_exe() is not None),
            item("Set up AI keys…", lambda: self.later(self.setup_keys)),
            item("Allow unlocking from my phone…", lambda: self.later(self.toggle_unlock),
                 checked=lambda _i: self._unlock_on()),
            sep,
            item(lambda _i: "Resume agent" if self.agent.paused else "Pause agent", self.toggle_pause),
            item("Open log", lambda: os.startfile(LOG) if LOG.exists() else None),  # type: ignore[attr-defined]
            item("Open settings folder", lambda: os.startfile(HOME)),  # type: ignore[attr-defined]
            sep,
            item("Start at login", self.toggle_login, checked=lambda _i: login_enabled(),
                 enabled=getattr(sys, "frozen", False)),
            item("Quit Lapwing", self.quit),
        )

    def toggle_pause(self) -> None:
        if self.agent.paused:
            self.agent.paused = False
            self.agent.start()
        else:
            self.agent.paused = True
            threading.Thread(target=self.agent.stop, daemon=True).start()
        self._changed()

    def toggle_login(self) -> None:
        set_login(not login_enabled())
        self._changed()

    def pair_or_disconnect(self) -> None:
        if self.status.phone:
            self.disconnect(self.status.phone)
        else:
            self.show_pairing()

    def disconnect(self, name: str) -> None:
        from tkinter import messagebox

        if not messagebox.askyesno("Lapwing", f"Disconnect {name}?\n\nIt won't be able to reach this PC until you "
                                   "pair it again.", parent=self.root):
            return
        r = subprocess.run([*cli_command(), "phones", "--remove", name], capture_output=True, text=True,
                           creationflags=CREATE_NO_WINDOW)
        if r.returncode != 0:
            messagebox.showerror("Lapwing", (r.stderr or r.stdout or "Couldn't disconnect.").strip(), parent=self.root)
            return
        self.status.phone, self.status.phone_open = None, False
        threading.Thread(target=self.agent.restart, daemon=True).start()

    def show_pairing(self) -> None:
        if self.pairing is None or not self.pairing.alive:
            self.pairing = PairWindow(self, on_paired=lambda: threading.Thread(target=self.agent.restart,
                                                                               daemon=True).start())
        self.pairing.show()

    def open_panel(self) -> bool:
        """The desktop panel: models and keys, phones, activity, settings. It asks us to restart the agent through
        a request file (see _drain). False if it isn't installed or won't start."""
        exe = panel_exe()
        if exe is None:
            return False
        try:
            subprocess.Popen([str(exe)], cwd=str(exe.parent))
        except OSError as e:
            log.warning("tray: couldn't open the panel: %s", e)
            return False
        return True

    def setup_keys(self) -> None:
        """Keys go in the panel when it's installed; otherwise `lapwing-cli setup` asks for them in a console
        window, and the agent restarts when it closes."""
        if self.open_panel():
            return
        try:
            p = subprocess.Popen([*cli_command(), "setup"], creationflags=CREATE_NEW_CONSOLE)
        except OSError as e:
            from tkinter import messagebox

            messagebox.showerror("Lapwing", f"Couldn't open setup: {e}", parent=self.root)
            return

        def wait() -> None:
            p.wait()
            self.status.needs_keys = False
            self.agent.restart()
        threading.Thread(target=wait, daemon=True).start()

    @staticmethod
    def _unlock_on() -> bool:
        from . import unlock

        return unlock.service_state() != "not installed"

    def toggle_unlock(self) -> None:
        """Turn the lock-screen service on (admin prompt, then its QR code) or off."""
        from tkinter import messagebox

        if self._unlock_on():
            if not messagebox.askyesno("Lapwing", "Turn off unlocking from your phone?\n\nWindows asks an "
                                       "administrator to confirm. You can turn it on again any time.",
                                       parent=self.root):
                return
            action = "disable"
        else:
            if not messagebox.askokcancel(
                    "Lapwing", "Allow unlocking this PC from your phone?\n\nWhen it's locked, Take control "
                    "can then type on the lock screen, and you enter your PIN yourself (Lapwing never stores "
                    "it). Only your phone can do this.\n\nWindows asks an administrator to confirm, then "
                    "shows a code to scan in the Lapwing app (⋯ → Unlock from phone).", parent=self.root):
                return
            action = "enable"
        subprocess.Popen([*cli_command(), "unlock", action, "--dialogs"],  # asks for admin, then shows windows
                         creationflags=CREATE_NO_WINDOW)

    def quit(self) -> None:
        self.agent.quitting = True
        self.agent.stop()
        if self.icon is not None:
            self.icon.stop()
        self.later(self.root.destroy)

    def run(self) -> None:
        self.icon = tray_icon_class()(APP_NAME, icon_image("busy"), "Lapwing: Starting…", menu=self._menu())
        self.icon.run_detached()
        self.agent.start()
        self.root.after(150, self._drain)
        self.root.mainloop()


def stop_guests() -> None:
    """The Stop on the bar and in the menu: the agent ends every invite's session (guests.py checks this file)."""
    from .invites import STOP_FILE

    STOP_FILE.parent.mkdir(parents=True, exist_ok=True)
    STOP_FILE.touch()


class GuestBar:
    """"<name> is watching your screen · Stop": a small always-on-top window at the top centre while a guest (an
    invite) is in, like the Mac menu bar app's bar."""

    def __init__(self, root, on_stop: Callable[[], None]):
        self.root, self.on_stop = root, on_stop
        self.win = None
        self.label = None

    def _make(self) -> None:
        import tkinter as tk

        w = tk.Toplevel(self.root)
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        w.configure(bg="#1f2937")
        frame = tk.Frame(w, bg="#1f2937", padx=12, pady=6)
        frame.pack()
        tk.Label(frame, text="\u25cf", fg="#ef4444", bg="#1f2937", font=("Segoe UI", 11)).pack(side="left")
        self.label = tk.Label(frame, fg="white", bg="#1f2937", font=("Segoe UI", 10, "bold"))
        self.label.pack(side="left", padx=(6, 12))
        tk.Button(frame, text="Stop", command=self.on_stop, relief="flat", bg="#ef4444", fg="white",
                  activebackground="#dc2626", activeforeground="white", padx=12).pack(side="left")
        self.win = w

    def show(self, names: list[str]) -> None:
        if not names:
            if self.win is not None:
                self.win.withdraw()
            return
        if self.win is None:
            self._make()
        verb = "is" if len(names) == 1 else "are"
        self.label.configure(text=f"{', '.join(names)} {verb} watching your screen")  # type: ignore[union-attr]
        self.win.update_idletasks()  # type: ignore[union-attr]
        width = self.win.winfo_reqwidth()  # type: ignore[union-attr]
        x = (self.win.winfo_screenwidth() - width) // 2  # type: ignore[union-attr]
        self.win.geometry(f"+{x}+8")  # type: ignore[union-attr]
        self.win.deiconify()  # type: ignore[union-attr]
        self.win.lift()  # type: ignore[union-attr]


class PairWindow:
    """Runs `lapwing-cli pair --json` and shows its QR code (same JSON events as the Mac app reads)."""

    def __init__(self, app: TrayApp, on_paired: Callable[[], None]):
        import tkinter as tk

        self.app, self.on_paired = app, on_paired
        self.win = tk.Toplevel(app.root)
        self.win.title("Lapwing: pair a phone")
        self.win.resizable(False, False)
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        self.alive = True
        tk.Label(self.win, text="Pair a phone", font=("Segoe UI", 16, "bold")).pack(padx=24, pady=(20, 8))
        self.qr = tk.Label(self.win, width=300, height=300)
        self.qr.pack(padx=24)
        self.text = tk.Label(self.win, wraplength=320, justify="center", font=("Segoe UI", 10),
                             text="Preparing a secure pairing code…")
        self.text.pack(padx=24, pady=12)
        self.copy = tk.Button(self.win, text="Copy link", command=self.copy_link)
        self.link = ""
        self.photo = None
        self.proc: subprocess.Popen | None = None
        self.start()

    def show(self) -> None:
        self.win.deiconify()
        self.win.lift()
        self.win.attributes("-topmost", True)
        self.win.after(500, lambda: self.win.attributes("-topmost", False))
        self.win.focus_force()

    def start(self) -> None:
        env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}
        try:
            self.proc = subprocess.Popen([*cli_command(), "pair", "--json"], stdout=subprocess.PIPE,
                                         stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, env=env,
                                         creationflags=CREATE_NO_WINDOW)
        except OSError as e:
            self.text.config(text=f"Couldn't start pairing: {e}")
            return
        threading.Thread(target=self._read, args=(self.proc,), daemon=True).start()

    def _read(self, proc: subprocess.Popen) -> None:
        assert proc.stdout is not None
        for raw in proc.stdout:
            try:
                ev = json.loads(raw)
            except ValueError:
                continue
            self.app.later(lambda ev=ev: self.handle(ev))

    def handle(self, ev: dict) -> None:
        if not self.alive:
            return
        import tkinter as tk

        kind = ev.get("event")
        if kind == "qr":
            import segno

            self.link = str(ev.get("url", ""))
            png = segno.make(self.link, error="m").png_data_uri(scale=6, border=2)
            self.photo = tk.PhotoImage(data=base64.b64decode(png.split(",", 1)[1]))
            self.qr.config(image=self.photo, width=self.photo.width(), height=self.photo.height())
            self.copy.pack(pady=(0, 18))
            self.text.config(text="In the Lapwing app on your phone, tap Pair laptop and scan this code.\n"
                                  "It works once and expires in 10 minutes.\n"
                                  "This PC works with one phone: a new phone replaces the one paired now.")
        elif kind == "paired":
            self.qr.config(image="", text="✓", font=("Segoe UI", 64), fg="#16a34a")
            self.copy.pack_forget()
            self.text.config(text=f"Paired with {ev.get('phone') or 'your phone'}.\nEnd-to-end encrypted.")
            self.on_paired()
            self.win.after(3000, self.close)
        elif kind == "error":
            self.copy.pack_forget()
            self.text.config(text=f"{ev.get('message') or 'Pairing failed.'}\nClose this and choose Pair a phone "
                                  "again.")

    def copy_link(self) -> None:
        self.win.clipboard_clear()
        self.win.clipboard_append(self.link)
        self.text.config(text="Link copied. In the app: Pair laptop → No camera? Paste the link.")

    def close(self) -> None:
        self.alive = False
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()  # the offer simply expires unused
        self.win.destroy()


def _single_instance() -> bool:
    import ctypes

    k = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    k.CreateMutexW.argtypes, k.CreateMutexW.restype = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p], \
        ctypes.c_void_p
    _single_instance.handle = k.CreateMutexW(None, 0, "Local\\LapwingTray")  # type: ignore[attr-defined]
    return ctypes.get_last_error() != 183  # ERROR_ALREADY_EXISTS


def main() -> None:
    HOME.mkdir(parents=True, exist_ok=True)
    if not _single_instance():
        import tkinter as tk
        from tkinter import messagebox

        r = tk.Tk()
        r.withdraw()
        messagebox.showinfo("Lapwing", "Lapwing is already running: look for its icon by the clock "
                            "(you may need to click ^ to see it).")
        return
    from . import win

    win.dpi_aware()
    TrayApp().run()
    time.sleep(0.2)
