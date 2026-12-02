"""Clipboard sync between phone and computer (the platform clipboard is faked)."""
import pytest

from deskpilot_agent import clipboard


class FakeBoard:
    def __init__(self, text=None):
        self.text, self.count, self.pasted = text, 1, 0
        self.secret, self.front_blocked = False, None

    def is_secret(self):
        return self.secret

    def paste_blocked(self, phone):
        return self.front_blocked

    def read(self):
        return self.text

    def write(self, t):
        self.text, self.count = t, self.count + 1
        return True

    def press_paste(self):
        self.pasted += 1
        return True


@pytest.fixture
def board(monkeypatch):
    b = FakeBoard()
    for name in ("read", "write", "press_paste", "is_secret", "paste_blocked"):
        monkeypatch.setattr(clipboard, name, getattr(b, name))
    monkeypatch.setattr(clipboard, "available", lambda: True)
    return b


class Recorder:
    def __init__(self):
        self.sent = []

    async def __call__(self, type_, payload=None, session_id=None, to=None):
        self.sent.append((type_, payload or {}, to))


async def test_phone_text_lands_on_the_computer_clipboard(board):
    rec = Recorder()
    sync = clipboard.ClipboardSync(rec)
    await sync.handle("clipboard.set", {"text": "hello"}, "s", "p1")
    assert board.text == "hello" and board.pasted == 0
    assert rec.sent[-1] == ("clipboard.status", {"ok": True, "action": "set", "chars": 5, "pasted": False}, ["p1"])


async def test_paste_presses_paste_after_copying(board):
    rec = Recorder()
    await clipboard.ClipboardSync(rec).handle("clipboard.set", {"text": "x", "paste": True}, "s", "p1")
    assert board.pasted == 1 and rec.sent[-1][1]["pasted"] is True


async def test_get_answers_only_the_phone_that_asked(board):
    board.text = "from the computer"
    rec = Recorder()
    await clipboard.ClipboardSync(rec).handle("clipboard.get", {}, "s", "p1")
    assert rec.sent == [("clipboard.text", {"text": "from the computer", "reason": "requested", "cut": False},
                         ["p1"])]


async def test_empty_clipboard_and_long_text(board):
    rec = Recorder()
    sync = clipboard.ClipboardSync(rec)
    await sync.handle("clipboard.get", {}, "s", "p1")
    assert rec.sent[-1][0] == "clipboard.status" and rec.sent[-1][1]["ok"] is False
    board.text = "a" * (clipboard.MAX_CHARS + 5)
    await sync.handle("clipboard.get", {}, "s", "p1")
    assert len(rec.sent[-1][1]["text"]) == clipboard.MAX_CHARS and rec.sent[-1][1]["cut"] is True


async def test_turned_off_in_settings(board):
    rec = Recorder()
    await clipboard.ClipboardSync(rec, enabled=False).handle("clipboard.get", {}, "s", "p1")
    assert rec.sent[-1][1]["ok"] is False and "turned off" in rec.sent[-1][1]["error"]



async def test_paste_only_presses_paste_where_the_phone_may_type(board):
    board.front_blocked = "Mail"
    rec = Recorder()
    await clipboard.ClipboardSync(rec).handle("clipboard.set", {"text": "x", "paste": True}, "s", "p1")
    status = rec.sent[-1][1]
    assert board.text == "x" and board.pasted == 0  # copied, not pasted
    assert status["ok"] is True and status["pasted"] is False and "Mail" in status["error"]


async def test_a_copied_password_goes_only_to_a_phone_with_full_access(board, monkeypatch):
    from deskpilot_agent import policy
    from deskpilot_agent.policy import Policy

    board.text, board.secret = "hunter2", True
    policy.save_all({"guest": Policy(folders={"~/Downloads": "read"}), "owner": policy.OWNER})
    rec = Recorder()
    sync = clipboard.ClipboardSync(rec)
    await sync.handle("clipboard.get", {}, "s", "guest")
    assert rec.sent[-1][0] == "clipboard.status" and "password" in rec.sent[-1][1]["error"]
    assert all("hunter2" not in str(m) for m in rec.sent)
    await sync.handle("clipboard.get", {}, "s", "owner")
    assert rec.sent[-1] == ("clipboard.text", {"text": "hunter2", "reason": "requested", "cut": False}, ["owner"])
    board.secret = False
    await sync.handle("clipboard.get", {}, "s", "guest")  # ordinary text: every phone
    assert rec.sent[-1][0] == "clipboard.text"
