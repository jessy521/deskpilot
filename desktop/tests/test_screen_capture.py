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


# ---- Windows: Desktop Duplication path (logic only; the capture itself is tested on Windows) ----
def test_pointer_is_blended_and_clipped_at_the_edges():
    from deskpilot_agent.stream.dxgi import draw_pointer

    frame = np.full((4, 4, 4), 100, np.uint8)
    color = np.zeros((2, 2, 3), np.uint16)
    color[0, 0] = 255                              # opaque white pixel (premultiplied)
    alpha = np.zeros((2, 2, 1), np.uint16)
    alpha[0, 0] = 255
    alpha[1, 1] = 0                                # transparent: background stays
    draw_pointer(frame, color, alpha, 3, 3)        # only its top-left pixel lands inside the frame
    assert (frame[3, 3, :3] == 255).all() and frame[3, 3, 3] == 100
    assert (frame[:3, :, :3] == 100).all()
    draw_pointer(frame, color, alpha, -5, -5)      # fully outside: nothing happens, no error


class FakeDXGI:
    def __init__(self, frames, locked=False):
        self.frames, self._locked, self.closed = list(frames), locked, False

    def locked(self):
        return self._locked

    def grab(self):
        from deskpilot_agent.stream import dxgi

        f = self.frames.pop(0)
        if isinstance(f, Exception):
            raise dxgi.CaptureError(str(f))
        return f

    def close(self):
        self.closed = True


class FakeMSS2:
    def grab(self, _mon):
        return np.full((2, 4, 4), 7, np.uint8)


def _win_grabber(dx):
    g = screen._Grabber(max_width=4)
    g.sct, g.mon, g.step, g.w, g.h = FakeMSS2(), {}, 1, 4, 2
    g.dxgi, g._dxgi_ok = dx, True
    return g


def test_dxgi_frames_are_used_when_it_works():
    g = _win_grabber(FakeDXGI([b"d" * 32]))
    assert g._grab() == b"d" * 32


def test_locked_pc_uses_the_older_capture():
    g = _win_grabber(FakeDXGI([b"d" * 32], locked=True))
    assert g._grab() == bytes([7]) * 32


def test_dxcam_access_loss_raises_instead_of_retrying_forever():
    """dxcam 0.3 retries in a `while True` loop inside grab() while the lock screen is up, which froze the
    capture thread (and the phone's view) until someone unlocked at the PC."""
    from deskpilot_agent.stream import dxgi

    class LoopingCam:  # dxcam's shape: grab() -> _acquire_new_frame() -> _recover_output() on access loss
        def _recover_output(self):
            raise AssertionError("dxcam's own recovery ran: it never returns while the PC is locked")

        def grab(self):
            self._recover_output()

    cam = LoopingCam()
    dxgi.no_self_recovery(cam)
    with pytest.raises(dxgi.CaptureError, match="lost access"):
        cam.grab()

    cap = dxgi.DesktopCapture(4, 0, 0, 4, 2)
    cap.cam = cam
    with pytest.raises(dxgi.CaptureError):  # grab() passes it on: the grabber closes it and falls back
        cap.grab()


def test_dxgi_failure_falls_back_and_waits_before_retrying(monkeypatch):
    dx = FakeDXGI([RuntimeError("access lost")])
    g = _win_grabber(dx)
    assert g._grab() == bytes([7]) * 32  # this frame from mss
    assert dx.closed and g.dxgi is None and g._dxgi_retry > 0
    assert g._grab() == bytes([7]) * 32  # no retry yet (5 s back-off)


def test_setup_from_source_runs_in_a_console_python(monkeypatch, tmp_path):
    """Run from source with pythonw.exe (no console), the tray's "Set up…" must start python.exe, or the setup
    window it opens can neither read input nor print."""
    import sys

    from deskpilot_agent import tray

    monkeypatch.delattr(sys, "frozen", raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "pythonw.exe"))
    assert tray.cli_command() == [str(tmp_path / "python.exe"), "-m", "deskpilot_agent"]
    monkeypatch.setattr(sys, "executable", str(tmp_path / "python.exe"))
    assert tray.cli_command()[0] == str(tmp_path / "python.exe")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "Lapwing.exe"))
    assert tray.cli_command() == [str(tmp_path / "lapwing-cli.exe")]


def test_a_software_encoder_that_cant_keep_up_steps_down_once_and_remembers(tmp_path, monkeypatch):
    from deskpilot_agent.stream import screen

    monkeypatch.setattr(screen, "STREAM_STATE", str(tmp_path / "stream.json"))
    pub = screen.ScreenPublisher("https://x", "t", max_width=1920)
    restarts = []
    monkeypatch.setattr(pub, "restart", lambda: restarts.append(pub.max_width))
    pub._on_sample(True, "cpu")      # hardware: never steps down
    pub._on_sample(True, "cpu")
    pub._on_sample(False, "cpu")     # software, once: not yet
    pub._on_sample(False, "none")    # a good sample resets the count
    pub._on_sample(False, "cpu")
    assert restarts == [] and pub.max_width == 1920
    pub._on_sample(False, "cpu")     # twice in a row
    assert restarts == [1280] and pub.max_width == 1280
    pub._on_sample(False, "cpu")
    pub._on_sample(False, "cpu")
    assert restarts == [1280]        # already down: no more restarts
    assert screen.learned_width() == 1280
    assert screen.ScreenPublisher("https://x", "t", max_width=1920).max_width == 1280  # next stream starts small
