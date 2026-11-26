"""The live screen's capture paths: ScreenCaptureKit (macOS fast path) and mss, both BGRA."""
import numpy as np
import pytest

from deskpilot_agent.stream import screen


class FakeSCK:
    def __init__(self, w=4, h=2, frame=b"x" * 32, error=None):
        self.w, self.h, self.points = w, h, (2, 1)
        self.frame, self.error, self.stopped = frame, error, False

    def latest(self):
        return 1, self.frame

    def stop(self):
        self.stopped = True


def test_sck_frames_are_passed_through_unchanged():
    g = screen._Grabber(max_width=4)
    g.w, g.h = 4, 2
    g.sck = FakeSCK()
    a, b = g._grab(), g._grab()
    assert a is b  # same object while nothing changed: the publisher's change check is an identity check


def test_sck_stopped_and_restart_fails_means_screen_unavailable(monkeypatch):
    from deskpilot_agent.stream import sck

    class Failing:
        def __init__(self, *a, **k):
            pass

        def start(self, timeout):
            raise sck.CaptureError("display asleep")

    monkeypatch.setattr(sck, "ScreenCapture", Failing)
    g = screen._Grabber(max_width=4)
    g.w, g.h = 4, 2
    old = g.sck = FakeSCK(error="stopped")
    with pytest.raises(screen.ScreenUnavailable):
        g._grab()
    assert old.stopped


def test_sck_restart_with_a_new_display_size_asks_for_a_new_stream(monkeypatch):
    from deskpilot_agent.stream import sck

    class Resized(FakeSCK):
        def __init__(self, *a, **k):
            super().__init__(w=8, h=4)

        def start(self, timeout):
            pass

    monkeypatch.setattr(sck, "ScreenCapture", Resized)
    g = screen._Grabber(max_width=8)
    g.w, g.h = 4, 2
    g.sck = FakeSCK(error="stopped")
    with pytest.raises(screen.ScreenUnavailable, match="size"):
        g._grab()


def test_mss_frames_stay_bgra_and_are_downscaled():
    class FakeMSS:
        def grab(self, _mon):
            px = np.zeros((4, 8, 4), np.uint8)
            px[..., 0], px[..., 2], px[..., 3] = 10, 200, 255  # B=10, R=200
            return px

    g = screen._Grabber(max_width=4)
    g.sct, g.mon, g.step, g.w, g.h = FakeMSS(), {}, 2, 4, 2
    frame = np.frombuffer(g._grab(), np.uint8).reshape(2, 4, 4)
    assert (frame[..., 0] == 10).all() and (frame[..., 2] == 200).all()  # no colour swap
