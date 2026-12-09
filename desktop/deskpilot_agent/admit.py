"""Asks the person at this computer whether to let a guest in (an invite link was opened). Deny unless someone
clicks Let in within ADMIT_TIMEOUT_S: a leaked link alone gets nobody in."""
from __future__ import annotations

import logging
import subprocess

from .osinfo import IS_MAC, IS_WINDOWS

log = logging.getLogger(__name__)

ADMIT_TIMEOUT_S = 60


def _clean(name: str) -> str:
    """A guest's name, safe to put in a dialog (it's typed by the guest)."""
    keep = "".join(c for c in name if c.isprintable() and c not in '"\\`$')
    return " ".join(keep.split())[:40] or "Someone"


def message(name: str, apps: list[str]) -> str:
    what = (f"see your screen and use {', '.join(apps)}" if apps else "see your screen")
    return (f"{_clean(name)} opened your Lapwing invite and wants to {what}.\n\n"
            "Only let them in if you sent them the link.")


def ask(name: str, apps: list[str]) -> bool:
    """True only if someone here chose Let in."""
    text = message(name, apps)
    try:
        if IS_MAC:
            script = (
                'display dialog (item 1 of argv) with title "Lapwing" buttons {"Deny", "Let in"} '
                f'default button "Deny" cancel button "Deny" with icon caution giving up after {ADMIT_TIMEOUT_S}'
            )
            r = subprocess.run(["osascript", "-e", f"on run argv\n{script}\nend run", text],
                               capture_output=True, text=True, timeout=ADMIT_TIMEOUT_S + 10)
            return r.returncode == 0 and "button returned:Let in" in r.stdout and "gave up:true" not in r.stdout
        if IS_WINDOWS:
            # WScript.Shell Popup: Yes/No (4), question icon (32), always on top (4096); -1 when it times out
            ps = ("$t = [Console]::In.ReadToEnd(); $s = New-Object -ComObject WScript.Shell; "
                  f"exit $s.Popup($t + \"`n`nLet them in?\", {ADMIT_TIMEOUT_S}, 'Lapwing', 4 + 32 + 4096)")
            r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], input=text,
                               capture_output=True, text=True, timeout=ADMIT_TIMEOUT_S + 10,
                               creationflags=0x08000000)  # no console window
            return r.returncode == 6  # Yes
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("invites: couldn't ask whether to let %s in (%s); denied", _clean(name), e)
    return False
