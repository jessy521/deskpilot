"""Privacy curtain: who may switch it on, and that it never ends with the computer unlocked."""
import pytest

from deskpilot_agent import curtain as cur
from deskpilot_agent.curtain_win import EscHold


class FakeHost:
    def __init__(self, unavailable=None):
        self.shown = False
        self.why = unavailable
        self.reason = None
        self.calls: list[str] = []

    def unavailable(self):
        return self.why

    def show(self):
        self.shown = True
        self.calls.append("show")

    def hide(self):
        self.shown = False
        self.calls.append("hide")

    def poll(self):
        r, self.reason = self.reason, None
        return r


class Harness:
    def __init__(self, host=None, running=True):
        self.sent: list[tuple] = []
        self.running = running
        self.now = 100.0
        self.host = host or FakeHost()
        self.c = cur.Curtain(self.send, lambda: self.running, self.host, lock=self.lock, clock=lambda: self.now)

    async def send(self, t, payload, sid=None, to=None):
        self.sent.append((t, payload, to))

    def lock(self):
        self.host.calls.append("lock")
        return True

    @property
    def last(self):
        return self.sent[-1]


@pytest.fixture(autouse=True)
def no_audit(monkeypatch):
    monkeypatch.setattr(cur, "_audit", lambda *a, **k: None)


async def test_on_and_off_by_the_owner_without_locking():
    h = Harness()
    await h.c.request(True, "p1", "s", allowed=True)
    assert h.host.shown and h.c.on
    assert h.last == ("curtain.state", {"on": True, "available": True}, None)  # every client hears it
    await h.c.request(False, "p1", "s", allowed=True)
    assert not h.host.shown and not h.c.on
    assert "lock" not in h.host.calls  # switching it off is the owner's choice


async def test_a_limited_phone_is_refused():
    h = Harness()
    await h.c.request(True, "p2", "s", allowed=False)
    assert not h.host.shown
    _, payload, to = h.last
    assert payload["on"] is False and "full access" in payload["message"] and to == ["p2"]


async def test_refused_without_a_host_or_live_screen():
    h = Harness(FakeHost(unavailable="needs the menu bar app"))
    await h.c.request(True, "p1", "s", allowed=True)
    assert not h.host.shown and h.last[1]["message"] == "needs the menu bar app"
    assert h.last[1]["available"] is False
    h = Harness(running=False)
    await h.c.request(True, "p1", "s", allowed=True)
    assert not h.host.shown and "live screen" in h.last[1]["message"]


async def test_the_live_screen_ending_locks_then_lifts():
    h = Harness()
    await h.c.request(True, "p1", "s", allowed=True)
    h.running = False
    await h.c.tick()
    h.now += cur.SCREEN_GONE_S - 1
    await h.c.tick()
    assert h.c.on  # a short gap (a restart) doesn't end it
    h.now += 2
    await h.c.tick()
    assert not h.c.on
    assert h.host.calls == ["show", "lock", "hide"]  # locked before it came down
    assert "locked" in h.last[1]["message"]


async def test_a_short_gap_is_forgiven():
    h = Harness()
    await h.c.request(True, "p1", "s", allowed=True)
    h.running = False
    await h.c.tick()
    h.running = True
    h.now += 5
    await h.c.tick()
    h.running = False
    h.now += 6
    await h.c.tick()
    assert h.c.on


async def test_esc_at_the_desk_reports_without_locking_twice():
    h = Harness()
    await h.c.request(True, "p1", "s", allowed=True)
    h.host.reason = "escape"  # the host locked and lifted it itself
    await h.c.tick()
    assert not h.c.on and h.host.calls == ["show"]
    assert "Esc" in h.last[1]["message"]


async def test_the_host_dying_locks():
    h = Harness()
    await h.c.request(True, "p1", "s", allowed=True)
    h.host.reason = "host"
    await h.c.tick()
    assert not h.c.on and h.host.calls == ["show", "lock"]  # its window is already gone


async def test_the_agent_stopping_locks():
    h = Harness()
    await h.c.request(True, "p1", "s", allowed=True)
    await h.c.lift("agent")
    assert h.host.calls == ["show", "lock", "hide"]


def test_mac_host_needs_the_menu_bar_app(monkeypatch, tmp_path):
    monkeypatch.setattr(cur, "ESCAPE_FILE", tmp_path / "curtain.escape")
    monkeypatch.delenv("LAPWING_CURTAIN", raising=False)
    host = cur.MacHost()
    assert host.unavailable()
    monkeypatch.setenv("LAPWING_CURTAIN", "1")
    assert host.unavailable() is None
    assert host.poll() is None
    (tmp_path / "curtain.escape").write_text("")
    assert host.poll() == "escape" and not (tmp_path / "curtain.escape").exists()
    host.parent = -1  # the app that started us is gone
    assert host.poll() == "host"


def test_esc_must_be_held():
    e = EscHold(3.0)
    e.down(10.0)
    e.down(11.0)  # auto-repeat doesn't restart the count
    assert not e.due(12.9)
    assert e.due(13.0)
    e.up()
    assert not e.due(20.0)
