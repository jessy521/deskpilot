"""Unlocking Windows from the phone: the key/link format (the phone app must match it) and the stream side."""
from __future__ import annotations

import base64
import json

import numpy as np
import pytest
from cryptography.exceptions import InvalidTag

from deskpilot_agent import e2ee, unlock
from deskpilot_agent.stream import control, screen


def test_link_round_trip_and_rejects_bad_codes():
    secret = bytes(range(32))
    link = unlock.make_link("64b0d5f7-86b5-4161-b74f-33cf910b0a46", secret)
    assert link.startswith("lapwing-unlock:1:64b0d5f7-")
    assert unlock.parse_link(link) == ("64b0d5f7-86b5-4161-b74f-33cf910b0a46", secret)
    with pytest.raises(ValueError):
        unlock.parse_link("lapwing://pair?x=1")
    with pytest.raises(ValueError):
        unlock.parse_link("lapwing-unlock:1:dev:" + e2ee.b64ue(b"short"))


def test_sealed_event_opens_only_with_the_unlock_key_for_this_pc():
    secret, dev = bytes(32), "dev-1"
    box = base64.b64decode(unlock.seal_event(secret, dev, {"t": "text", "s": "1234"}))
    key = e2ee.hkdf(secret, "unlock p2s")  # what the service holds; the phone derives the same
    body = json.loads(e2ee.unseal(key, box, b"dev-1|unlock"))
    assert body["t"] == "text" and body["s"] == "1234" and body["_id"] and body["_ts"]
    with pytest.raises(InvalidTag):
        e2ee.unseal(key, box, b"other-pc|unlock")
    with pytest.raises(InvalidTag):
        e2ee.unseal(secret, box, b"dev-1|unlock")  # the raw secret isn't the key


class FakeBridge:
    def __init__(self, reply):
        self.reply = reply

    def frame(self):
        return self.reply


def test_grabber_shows_the_lock_screen_from_the_helper(monkeypatch):
    from deskpilot_agent import osinfo

    monkeypatch.setattr(osinfo, "IS_WINDOWS", True)
    monkeypatch.setattr(unlock, "available", lambda: True)
    g = screen._Grabber(max_width=4)
    g.w, g.h = 4, 2
    px = np.zeros((4, 8, 4), np.uint8)
    px[..., 2] = 200  # BGRA red
    g.unlock = FakeBridge((unlock.OK, 8, 4, px.tobytes()))
    frame = np.frombuffer(g._lock_frame(), np.uint8).reshape(2, 4, 4)
    assert g.lock_view and (frame[..., 0] == 200).all() and (frame[..., 3] == 255).all()  # RGBA, opaque
    g.unlock = FakeBridge(unlock.NOT_LOCKED)
    assert g._lock_frame() is None and not g.lock_view


def test_control_state_carries_the_lock_flags():
    rc = control.RemoteControl(control.Display(0, 0, 100, 50), backend=control.InputBackend())
    rc.extra = {"locked": True, "unlock": True}
    st = rc.state()
    assert st["t"] == "ctl_state" and st["locked"] and st["unlock"] and st["w"] == 100
