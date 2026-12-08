"""The file browser (browse.py): what a client may see and do in the computer's folders, by its rules."""
import os

import pytest

from deskpilot_agent import browse, policy
from deskpilot_agent.browse import BrowseError, FileBrowser
from deskpilot_agent.config import Settings
from deskpilot_agent.policy import Policy
from deskpilot_agent.transfer import FileTransfers

C = "browser-1"


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = (tmp_path / "home").resolve()
    for d in ("Desktop", "Documents/Work/Contracts", "Downloads", ".ssh"):
        (h / d).mkdir(parents=True)
    (h / "Documents" / "notes.txt").write_text("hi")
    (h / "Documents" / "Work" / "plan.md").write_text("plan")
    (h / "Documents" / "Work" / "Contracts" / "a.pdf").write_bytes(b"%PDF")
    (h / ".ssh" / "id_ed25519").write_text("secret")
    (h / ".hidden-file").write_text("x")
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.setenv("USERPROFILE", str(h))
    return h


@pytest.fixture
def settings(home):
    return Settings(device_id="d", allowed_roots=[str(home)], blocked_paths=[str(home / ".ssh")])


def rules(folders: dict) -> Policy:
    policy.change(C, Policy(folders=folders), lambda _why: True)
    return policy.for_phone(C)


def names(out):
    return [e["name"] for e in out["entries"]]


# ---- places and listing ----
def test_full_access_places_and_listing(home, settings):
    full = policy.for_phone(C)  # no rules: full access
    assert [p["name"] for p in browse.places(settings, full)] == ["Home", "Desktop", "Documents", "Downloads"]
    out = browse.listing(settings, full, str(home), C)
    # folders first, then files, by name; the blocked folder never appears; dotfiles are listed
    assert names(out) == ["Desktop", "Documents", "Downloads", ".hidden-file"]
    assert out["parent"] is None and out["can"] == {"read": True, "write": True, "delete": True}
    docs = browse.listing(settings, full, str(home / "Documents"), C)
    assert docs["parent"] == str(home) and names(docs) == ["Work", "notes.txt"]
    assert docs["entries"][1]["size"] == 2 and not docs["entries"][1]["dir"]


def test_rules_decide_places_entries_and_buttons(home, settings):
    r = rules({str(home / "Documents" / "Work"): "read", str(home / "Documents" / "Work" / "Contracts"): "view"})
    assert browse.places(settings, r) == [{"name": "Work", "path": str(home / "Documents" / "Work")}]
    work = browse.listing(settings, r, str(home / "Documents" / "Work"), C)
    assert names(work) == ["Contracts", "plan.md"]
    assert work["parent"] is None  # the top of a place
    assert work["can"] == {"read": True, "write": False, "delete": False}
    contracts = browse.listing(settings, r, str(home / "Documents" / "Work" / "Contracts"), C)
    assert contracts["can"]["read"] is False and names(contracts) == ["a.pdf"]
    # a hidden folder on the way shows only the allowed folder inside it
    docs = browse.listing(settings, r, str(home / "Documents"), C)
    assert names(docs) == ["Work"]
    with pytest.raises(BrowseError):
        browse.listing(settings, r, str(home / "Desktop"), C)


def test_escapes_are_judged_by_where_they_lead(home, settings):
    r = rules({str(home / "Documents"): "write"})
    with pytest.raises(BrowseError):
        browse.listing(settings, r, str(home / "Documents" / ".." / "Desktop"), C)
    os.symlink(home / ".ssh", home / "Documents" / "keys")
    os.symlink(home / "Desktop", home / "Documents" / "desk")
    assert names(browse.listing(settings, r, str(home / "Documents"), C)) == ["Work", "notes.txt"]
    with pytest.raises(BrowseError, match="isn't available"):
        browse.check(settings, str(home / "Documents" / "keys" / "id_ed25519"), "read", C)
    full = policy.for_phone("someone-else")
    with pytest.raises(BrowseError):  # blocked whatever the rules say
        browse.listing(settings, full, str(home / ".ssh"), "someone-else")
    with pytest.raises(BrowseError, match="full path"):
        browse.check(settings, "Documents", "view", C)


def test_listing_stops_at_the_limit(home, settings, monkeypatch):
    monkeypatch.setattr(browse, "MAX_ENTRIES", 3)
    for i in range(5):
        (home / "Downloads" / f"f{i}").write_text("")
    out = browse.listing(settings, policy.for_phone(C), str(home / "Downloads"), C)
    assert names(out) == ["f0", "f1", "f2"] and out["more"] is True


def test_refusals_count_toward_the_pause(home, settings, monkeypatch):
    monkeypatch.setattr(policy, "PAUSE_AFTER", 3)
    r = rules({str(home / "Documents"): "view"})
    for _ in range(3):
        with pytest.raises(BrowseError):
            browse.check(settings, str(home / "Desktop"), "view", C)
    assert policy.for_phone(C).paused
    assert browse.places(settings, policy.for_phone(C)) == []
    assert r.folders  # (the rules themselves are kept)


# ---- changes ----
def test_mkdir_rename_trash_by_rules(home, settings, monkeypatch):
    docs = str(home / "Documents")
    rules({docs: {"level": "write", "delete": False}})
    made = browse.make_folder(settings, docs, "Taxes", C)
    assert made.is_dir()
    with pytest.raises(BrowseError, match="already"):
        browse.make_folder(settings, docs, "Taxes", C)
    for bad in ("../x", "a/b", ".secret", "", "a:b"):
        with pytest.raises(BrowseError, match="plain name"):
            browse.make_folder(settings, docs, bad, C)
    moved = browse.rename(settings, str(home / "Documents" / "notes.txt"), "notes-2026.txt", C)
    assert moved.read_text() == "hi" and not (home / "Documents" / "notes.txt").exists()
    with pytest.raises(BrowseError, match="already"):
        browse.rename(settings, str(moved), "Taxes", C)
    with pytest.raises(BrowseError, match="not delete"):
        browse.trash(settings, str(moved), C)

    rules({docs: {"level": "write", "delete": True}})
    trashed = []
    import send2trash

    monkeypatch.setattr(send2trash, "send2trash", trashed.append)
    browse.trash(settings, str(moved), C)
    assert trashed == [str(moved)]
    with pytest.raises(BrowseError):
        browse.trash(settings, str(home), C)  # outside the rules (and never Home itself)


def test_read_only_folder_refuses_changes(home, settings):
    docs = str(home / "Documents")
    rules({docs: "read"})
    with pytest.raises(BrowseError, match="only read files"):
        browse.make_folder(settings, docs, "x", C)
    with pytest.raises(BrowseError):
        browse.rename(settings, str(home / "Documents" / "notes.txt"), "y.txt", C)


# ---- the messages ----
class Wire:
    def __init__(self):
        self.sent = []

    async def __call__(self, type_, payload=None, sid=None, to=None):
        self.sent.append((type_, payload, to))


async def test_messages_reply_only_to_the_asker(home, settings):
    w = Wire()
    fb = FileBrowser(settings, w, FileTransfers(w))
    await fb.handle("fs.places", {"req": "1"}, None, C)
    await fb.handle("fs.list", {"req": "2", "path": str(home / "Documents")}, None, C)
    await fb.handle("fs.list", {"req": "3", "path": str(home / ".ssh")}, None, C)
    await fb.handle("fs.mkdir", {"req": "4", "path": str(home), "name": "New"}, None, C)
    types = [(t, p["req"], to) for t, p, to in w.sent]
    assert types == [("fs.places", "1", [C]), ("fs.list", "2", [C]), ("fs.result", "3", [C]),
                     ("fs.result", "4", [C])]
    assert w.sent[2][1]["ok"] is False and "isn't available" in w.sent[2][1]["error"]
    assert w.sent[3][1] == {"req": "4", "ok": True, "path": str(home / "New")}


async def test_download_answers_then_sends_the_file(home, settings, monkeypatch):
    w = Wire()
    tr = FileTransfers(w)
    got = []

    async def fake_send_file(path, to=None):
        got.append((path, to))
        return {"ok": True}

    monkeypatch.setattr(tr, "send_file", fake_send_file)
    fb = FileBrowser(settings, w, tr)
    await fb.handle("fs.get", {"req": "g", "path": str(home / "Documents" / "notes.txt")}, None, C)
    assert w.sent[0][1] == {"req": "g", "ok": True}
    assert got == [(home / "Documents" / "notes.txt", [C])]
    await fb.handle("fs.get", {"req": "h", "path": str(home / "Documents")}, None, C)
    assert w.sent[1][1]["ok"] is False and "Only files" in w.sent[1][1]["error"]
    rules({str(home / "Documents"): "view"})
    await fb.handle("fs.get", {"req": "i", "path": str(home / "Documents" / "notes.txt")}, None, C)
    assert w.sent[2][1]["ok"] is False and len(got) == 1


async def test_upload_goes_into_the_chosen_folder_if_allowed(home, settings):
    w = Wire()
    tr = FileTransfers(w, folder=home / "Downloads" / "Lapwing", settings=settings)
    rules({str(home / "Documents"): "write", str(home / "Desktop"): "read",
           str(home / "Downloads" / "Lapwing"): "write"})
    await tr.handle("file.offer", {"id": "u1", "name": "a.txt", "size": 3, "dir": str(home / "Desktop")}, None, C)
    assert w.sent[-1][0] == "file.reject"
    await tr.handle("file.offer", {"id": "u2", "name": "a.txt", "size": 3, "dir": str(home / "Documents")}, None, C)
    assert w.sent[-1][0] == "file.accept"
    import base64
    import hashlib

    await tr.handle("file.chunk", {"id": "u2", "seq": 0, "data": base64.b64encode(b"abc").decode()}, None, C)
    await tr.handle("file.done", {"id": "u2", "sha256": hashlib.sha256(b"abc").hexdigest()}, None, C)
    assert (home / "Documents" / "a.txt").read_bytes() == b"abc"
    assert w.sent[-1][0] == "file.saved"
