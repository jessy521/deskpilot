"""Long-term notes the agent keeps about this user and computer (~/.deskpilot/memory.md).

The file sits in a folder the file tools can't touch, so only the `memory` tool changes it, and every new
note is approved on the phone: a web page or document can't quietly plant lasting instructions.
"""
from __future__ import annotations

from . import config

MAX_NOTES = 60
MAX_NOTE_CHARS = 300


def _path():
    return config.HOME / "memory.md"


def load_notes() -> list[str]:
    try:
        text = _path().read_text()
    except OSError:
        return []
    return [line[2:].strip() for line in text.splitlines() if line.startswith("- ") and line[2:].strip()]


def save_notes(notes: list[str]) -> None:
    config.HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
    p = _path()
    p.write_text("# Lapwing memory\n\n" + "".join(f"- {n}\n" for n in notes))
    p.chmod(0o600)


def add_note(note: str) -> tuple[bool, str]:
    note = " ".join(note.split())[:MAX_NOTE_CHARS]
    if not note:
        return False, "empty note"
    notes = load_notes()
    if note in notes:
        return True, "already remembered"
    if len(notes) >= MAX_NOTES:
        return False, f"memory is full ({MAX_NOTES} notes); remove an outdated note first"
    save_notes([*notes, note])
    return True, f"remembered note {len(notes) + 1}"


def remove_note(number: int) -> tuple[bool, str]:
    notes = load_notes()
    if not 1 <= number <= len(notes):
        return False, f"no note {number}; there are {len(notes)}"
    gone = notes.pop(number - 1)
    save_notes(notes)
    return True, f"forgot: {gone}"
