import json

from deskpilot_agent.stream.control import KEYCODES, Display, InputBackend, RemoteControl


class Recorder(InputBackend):
    def __init__(self):
        self.calls = []

    def move(self, p, dragging):
        self.calls.append(("move", p, dragging))

    def click(self, p, button, count):
        self.calls.append(("click", p, button, count))

    def button(self, p, button, down):
        self.calls.append(("button", p, down))

    def scroll(self, dx, dy):
        self.calls.append(("scroll", dx, dy))

    def text(self, s):
        self.calls.append(("text", s))

    def key(self, code, mods):
        self.calls.append(("key", code, mods))


def make(enabled=True):
    rec, states = Recorder(), []
    rc = RemoteControl(Display(0, 0, 1441, 901), enabled=enabled, backend=rec, on_state=states.append)
    return rc, rec, states


def send(rc, **ev):
    rc.handle(json.dumps(ev))


def test_ignores_input_until_control_on():
    rc, rec, _ = make()
    send(rc, t="click", x=0.5, y=0.5)
    assert rec.calls == []


def test_click_maps_normalized_to_points_and_clamps():
    rc, rec, states = make()
    send(rc, t="ctl", on=True)
    assert states[-1]["on"] is True and states[-1]["w"] == 1441
    send(rc, t="click", x=0.5, y=0.5, b="right", n=2)
    send(rc, t="click", x=1.7, y=-3)
    assert rec.calls[0] == ("click", (720.0, 450.0), "right", 2)
    assert rec.calls[1] == ("click", (1440.0, 0.0), "left", 1)


def test_drag_moves_are_marked_and_stop_releases_button():
    rc, rec, _ = make()
    send(rc, t="ctl", on=True)
    send(rc, t="down", x=0.1, y=0.1)
    send(rc, t="move", x=0.2, y=0.2)
    rc.stop()
    assert rec.calls[1][0] == "move" and rec.calls[1][2] is True
    assert rec.calls[-1][0] == "button" and rec.calls[-1][2] is False
    assert rc.active is False


def test_keys_text_scroll_and_unknown_mods_dropped():
    rc, rec, _ = make()
    send(rc, t="ctl", on=True)
    send(rc, t="key", k="C", mods=["cmd", "evil"])
    send(rc, t="key", k="nope")
    send(rc, t="text", s="héllo 👋")
    send(rc, t="scroll", dx=0, dy=-40)
    assert rec.calls == [("key", KEYCODES["c"], ["cmd"]), ("text", "héllo 👋"), ("scroll", 0, -40)]


def test_disabled_in_settings_refuses_control():
    rc, rec, states = make(enabled=False)
    send(rc, t="ctl", on=True)
    send(rc, t="click", x=0.5, y=0.5)
    assert rc.active is False and rec.calls == [] and states[-1]["allowed"] is False


def test_garbage_is_ignored():
    rc, rec, _ = make()
    rc.handle(b"\xff not json")
    rc.handle("[1,2]")
    send(rc, t="ctl", on=True)
    send(rc, t="click", x="abc", y=0.5)
    assert rec.calls == []
