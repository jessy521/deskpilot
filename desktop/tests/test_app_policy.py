"""App permission rules: levels, the agent's app tools, take-over input and the live screen."""
import json

import numpy as np
import pytest

from deskpilot_agent import appwin, e2ee, policy
from deskpilot_agent.appwin import AppWin
from deskpilot_agent.config import Settings
from deskpilot_agent.policy import Policy
from deskpilot_agent.stream.control import Display, InputBackend, RemoteControl
from deskpilot_agent.tools import appcheck
from deskpilot_agent.tools.ui import SESSION, Item, UIPress

PHONE = "phone-1"
SPOTIFY = AppWin(("com.spotify.client", "spotify"), "Spotify", 11, (0, 0, 100, 100))
MAIL = AppWin(("com.apple.mail", "mail"), "Mail", 12, (100, 0, 100, 100))
NOTES = AppWin(("com.apple.notes", "notes"), "Notes", 13, (0, 100, 200, 100))
RULES = Policy(folders={"~": "write"}, apps_default="view",
               apps={"com.spotify.client": {"level": "write", "name": "Spotify"}, "Mail": "none"})


@pytest.fixture
def rules(monkeypatch):
    policy.save_all({PHONE: RULES})
    policy.use_phone(PHONE)
    monkeypatch.setattr(e2ee, "load_phones", lambda: {PHONE: object()})
    monkeypatch.setattr(appwin, "windows", lambda: [SPOTIFY, MAIL, NOTES])
    monkeypatch.setattr(appwin, "at", lambda x, y: next((w for w in (SPOTIFY, MAIL, NOTES) if w.contains(x, y)), None))
    return RULES


# ---- levels ----
def test_rules_match_by_bundle_id_or_name_and_others_get_the_default():
    assert RULES.app_level(SPOTIFY.ids) == "write"
    assert RULES.app_level(MAIL.ids) == "none"  # the rule names it "Mail"
    assert RULES.app_level(NOTES.ids) == "view"
    both = Policy(apps={"spotify": "read", "com.spotify.client": "write"})
    assert both.app_level(SPOTIFY.ids) == "read"  # two rules for one app: the stricter


def test_lapwing_file_managers_and_terminals_are_capped_for_a_restricted_phone():
    loose = Policy(folders={"~": "write"}, apps={"com.apple.finder": "write", "lapwing": "write"})
    assert loose.app_level(("com.apple.finder", "finder")) == "view"
    assert loose.app_level(("com.apple.terminal", "terminal")) == "view"
    assert loose.app_level(("com.jessy521.deskpilot.mac", "lapwing")) == "none"
    assert loose.app_level(("explorer.exe", "explorer.exe:cabinetwclass", "explorer")) == "view"
    assert loose.app_level(("explorer.exe", "explorer.exe:shell_traywnd", "explorer")) == "write"  # the taskbar
    assert policy.OWNER.app_level(("com.apple.finder",)) == "write"  # full access: no caps


def test_loosening_app_rules_needs_the_computer():
    assert policy.loosening(RULES, RULES.model_copy(update={"apps_default": "write"}))
    up = Policy(folders={"~": "write"}, apps_default="view", apps={"com.spotify.client": "write", "Mail": "read"})
    assert any("Mail" in x for x in policy.loosening(RULES, up))
    down = Policy(folders={"~": "write"}, apps_default="none", apps={"com.spotify.client": "read", "Mail": "none"})
    assert policy.loosening(RULES, down) == []


def test_the_agent_is_told_the_app_rules_but_not_the_hidden_apps():
    text = RULES.describe()
    assert "Spotify: use fully" in text and "other apps: see on screen only" in text
    assert "Mail" not in text


# ---- agent tools ----
def test_checks_by_name_pid_point_and_front(rules, monkeypatch):
    monkeypatch.setattr(appwin, "ids_for_name", lambda n: {"spotify": SPOTIFY.ids, "mail": MAIL.ids}.get(
        n.lower(), (n.lower(),)))
    monkeypatch.setattr(appwin, "ids_for_pid", lambda pid: {11: SPOTIFY.ids, 12: MAIL.ids, 13: NOTES.ids}[pid])
    appcheck.app_named("Spotify", "write")
    with pytest.raises(PermissionError, match="isn't available"):
        appcheck.app_named("Mail", "read")
    with pytest.raises(PermissionError, match="only see it on screen"):
        appcheck.app_pid(13, "Notes", "read")
    appcheck.at(50, 50, "write")
    with pytest.raises(PermissionError):
        appcheck.at(50, 150, "write")  # Notes
    monkeypatch.setattr(appwin, "front", lambda: NOTES)
    with pytest.raises(PermissionError):
        appcheck.front("write")


async def test_ui_press_is_refused_in_a_view_only_app(rules, monkeypatch):
    monkeypatch.setattr(appwin, "ids_for_pid", lambda pid: NOTES.ids)
    SESSION.app_name, SESSION.pid, SESSION.items = "Notes", 13, {"e1": Item(None, "AXButton", "New note")}
    try:
        r = await UIPress(Settings()).run("e1")
    finally:
        SESSION.app_name, SESSION.pid, SESSION.items = "", 0, {}
    assert not r.ok and "permission rules" in r.output


def test_screenshots_black_out_hidden_apps(rules):
    img = np.full((200, 200, 3), 255, np.uint8)
    out = appcheck.hide(img, (0, 0, 200, 200))
    assert (out[50, 150] == 28).all()  # Mail
    assert (out[50, 50] == 255).all() and (out[150, 100] == 255).all()  # Spotify, Notes (view: visible)
    assert (img == 255).all()  # the original isn't changed


def test_black_out_scales_to_the_picture():
    img = np.zeros((90, 144, 4), np.uint8) + 200
    appwin.black_out(img, [((720, 450, 720, 450), True)], (0, 0, 1440, 900))  # bottom-right quarter, 1/10 size
    assert (img[45:, 72:, :3] == 28).all() and (img[:45, :, :3] == 200).all() and (img[..., 3] == 200).all()


def test_windows_in_front_of_a_hidden_one_stay_visible():
    img = np.zeros((100, 100, 3), np.uint8) + 200
    # front to back: a visible window over the middle, then a hidden one filling the screen (Finder's desktop)
    appwin.black_out(img, [((25, 25, 50, 50), False), ((0, 0, 100, 100), True)], (0, 0, 100, 100))
    assert (img[50, 50] == 200).all() and (img[5, 5] == 28).all()
    img[:] = 200  # and a hidden window in front covers what's behind it
    appwin.black_out(img, [((25, 25, 50, 50), True), ((0, 0, 100, 100), False)], (0, 0, 100, 100))
    assert (img[50, 50] == 28).all() and (img[5, 5] == 200).all()


# ---- take-over ----
class Recorder(InputBackend):
    def __init__(self):
        self.calls = []

    def move(self, p, dragging):
        self.calls.append(("move", dragging))

    def click(self, p, button, count):
        self.calls.append(("click", p))

    def button(self, p, button, down):
        self.calls.append(("button", down))

    def scroll(self, dx, dy):
        self.calls.append(("scroll",))

    def text(self, s):
        self.calls.append(("text", s))

    def key(self, code, mods):
        self.calls.append(("key", code))


def control():
    rec = Recorder()
    rc = RemoteControl(Display(0, 0, 201, 201), backend=rec, guard=policy.input_blocked)
    rc.handle(json.dumps({"t": "ctl", "on": True}), PHONE)
    return rc, rec


def send(rc, **ev):
    rc.handle(json.dumps(ev), PHONE)


def test_take_over_reaches_only_apps_the_phone_may_control(rules, monkeypatch):
    monkeypatch.setattr(appwin, "front", lambda: SPOTIFY)
    rc, rec = control()
    send(rc, t="click", x=0.25, y=0.25)  # Spotify
    send(rc, t="click", x=0.75, y=0.25)  # Mail: hidden
    send(rc, t="click", x=0.5, y=0.75)  # Notes: view only
    assert [c[0] for c in rec.calls] == ["click"]
    send(rc, t="text", s="hi")
    assert rec.calls[-1] == ("text", "hi")

    monkeypatch.setattr(appwin, "front", lambda: NOTES)
    send(rc, t="text", s="no")
    send(rc, t="key", k="enter")
    assert rec.calls[-1] == ("text", "hi")


def test_a_drag_that_starts_on_a_blocked_app_is_dropped_whole(rules):
    rc, rec = control()
    send(rc, t="down", x=0.75, y=0.25)  # Mail
    send(rc, t="move", x=0.25, y=0.25)
    send(rc, t="up", x=0.25, y=0.25)  # released over Spotify
    assert ("button", True) not in rec.calls and ("button", False) not in rec.calls
    assert ("move", False) in rec.calls  # the pointer still moves, without dragging


def test_full_access_phones_never_look_up_windows(monkeypatch):
    monkeypatch.setattr(appwin, "at", lambda x, y: pytest.fail("looked up a window"))
    assert policy.input_blocked("phone-without-rules", (10, 10)) is None


# ---- live screen ----
def test_the_live_screen_hides_apps_any_phone_may_not_see(rules):
    from deskpilot_agent.stream.screen import _Grabber

    g = _Grabber(200)
    g.w, g.h, g.mon = 200, 200, {"left": 0, "top": 0, "width": 200, "height": 200}
    frame = bytes([255]) * (200 * 200 * 4)
    out = g._hide(frame)
    img = np.frombuffer(out, np.uint8).reshape(200, 200, 4)
    assert (img[50, 150, :3] == 28).all() and (img[50, 50] == 255).all()
    assert g._hide(frame) is out  # an unchanged screen stays the same object (cheap to skip)
    g._ex.shutdown()


def test_the_live_screen_is_untouched_when_every_phone_has_full_access(monkeypatch):
    from deskpilot_agent.stream.screen import _Grabber

    monkeypatch.setattr(e2ee, "load_phones", lambda: {"p": object()})
    monkeypatch.setattr(appwin, "windows", lambda: pytest.fail("listed windows"))
    g = _Grabber(200)
    frame = b"\x00" * 16
    assert g._hide(frame) is frame
    g._ex.shutdown()


def test_function_keys_reach_the_computer_on_both_tables():
    from deskpilot_agent import win
    from deskpilot_agent.stream.control import KEYCODES, KEYNAMES

    assert KEYCODES["f1"] == 122 and KEYCODES["f12"] == 111
    assert all(KEYNAMES[KEYCODES[f"f{i}"]] == f"f{i}" for i in range(1, 13))  # Windows looks keys up by name
    assert win.VK["f1"] == 0x70 and win.VK["f12"] == 0x7B
    rc, rec = None, Recorder()
    rc = RemoteControl(Display(0, 0, 100, 100), backend=rec)
    rc.handle(json.dumps({"t": "ctl", "on": True}), None)
    rc.handle(json.dumps({"t": "key", "k": "F5", "mods": []}), None)
    assert ("key", 96) in rec.calls


def test_a_browser_is_held_to_its_rules_like_a_phone(rules, monkeypatch):
    """Input from any paired client id goes through policy.input_blocked: here a view-only app."""
    monkeypatch.setattr(appwin, "front", lambda: NOTES)
    rc, rec = control()
    send(rc, t="key", k="f5")
    assert ("key", 96) not in rec.calls
