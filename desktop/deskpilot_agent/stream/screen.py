"""Publish the main display to LiveKit as a screenshare track, and accept take-over input.

Started on `stream.start` from the phone and stopped on `stream.stop`, so the
Mac only spends CPU/bandwidth while someone is watching. While the stream is up,
the phone can switch on take-over mode and send input over the LiveKit data
channel (see stream/control.py), which skips the backend for low latency.

macOS: the first run triggers the "Screen Recording" permission prompt for the
app running the agent (System Settings → Privacy & Security → Screen Recording).
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import math
import os
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

import httpx
import mss
import mss.exception
import numpy as np
from livekit import rtc

from ..e2ee import PairKeys
from .control import Display, RemoteControl

log = logging.getLogger(__name__)

INPUT_TOPIC = "input"
STATE_TOPIC = "input_state"
CONTROL_FPS = 30  # capture rate while the phone is driving, for responsive feedback
MAX_BITRATE = 6_000_000  # bps ceiling; WebRTC's congestion control goes lower on slow links
STATS_EVERY_S = 10  # log encoder stats (codec, hardware or not, fps, bitrate) this often
AUDIO_RATE, AUDIO_CHANNELS = 48000, 2
AUDIO_QUEUE = 25  # ~0.5 s of 20 ms buffers
LEAVE_GRACE_S = 45  # keep streaming this long after the phone drops out of the room, so it can rejoin
UNAVAILABLE_FPS = 1  # while the screen can't be captured (Windows lock screen): placeholder rate
LOCK_SCREEN_FPS = 5  # while showing the Windows lock screen through the unlock helper


def _unlock_available() -> bool:
    from ..osinfo import IS_WINDOWS

    if not IS_WINDOWS:
        return False
    from ..unlock import available

    return available()


# macOS: once mss's capture call (CGWindowListCreateImage) has stalled, it stays slow (30 s per frame on
# macOS 26) for every process, so later streams in this process go straight to `screencapture`.
_LEGACY_STALLED = False


class ScreenUnavailable(Exception):
    """The screen can't be captured right now. On Windows this is the lock screen (and UAC prompts): they
    run on a protected desktop that normal programs can't read."""


class _Grabber:
    """Screen capture on its own thread, so a stalled capture (e.g. while macOS is waiting on a
    Screen Recording permission prompt) can never freeze the agent's event loop — chat and approvals
    keep working. mss is used only from this one thread."""

    def __init__(self, max_width: int, timeout_s: float = 3.0,
                 on_audio: Callable[[bytes, int], None] | None = None):
        self._ex = ThreadPoolExecutor(1, thread_name_prefix="screen-grab")
        self.on_audio = on_audio  # the computer's sound, 48 kHz stereo 16-bit (None: no sound)
        self.loopback = None  # Windows: winaudio.Loopback
        self.max_width = max_width
        self.timeout_s = timeout_s
        self.sct = None
        self.unlock = None  # Windows: unlock.Bridge to the lock-screen helper, once it's found
        self.lock_view = False  # the last frame came from the lock screen (through the helper)
        self.fallback = False  # macOS: frames come from the `screencapture` tool instead of mss
        self._shot = ""         # temp file for those frames
        self.sck = None  # macOS: sck.ScreenCapture, the fast path (mss / screencapture are fallbacks)
        self.dxgi = None  # Windows: dxgi.DesktopCapture, the fast path (mss is the fallback)
        self._dxgi_ok = False  # Desktop Duplication worked once in this stream: worth retrying after a failure
        self._dxgi_retry = 0.0  # monotonic time of the next retry
        self._hid: tuple = (None, None, None)  # last (frame, window layers, blacked-out frame)

    async def _call(self, fn):
        return await asyncio.wait_for(asyncio.get_running_loop().run_in_executor(self._ex, fn), self.timeout_s)

    def _start_sck(self) -> bool:
        """macOS: start ScreenCaptureKit capture (GPU-scaled, with the pointer, ~1 ms per frame)."""
        from . import sck

        cap = sck.ScreenCapture(self.max_width, max_fps=CONTROL_FPS, on_audio=self.on_audio)
        try:
            cap.start(timeout=2.5)
        except sck.CaptureError as e:
            log.warning("screen capture: ScreenCaptureKit unavailable (%s); using the older capture", e)
            return False
        self.sck = cap
        return True

    async def open(self) -> None:
        from ..osinfo import IS_MAC

        if IS_MAC:
            from . import sck

            if sck.available() and await self._call(self._start_sck):
                pw, ph = self.sck.points  # main display: origin (0, 0) in global points, like mss
                self.mon = {"left": 0, "top": 0, "width": pw, "height": ph}
                self.w, self.h = self.sck.w, self.sck.h
                return

        def setup():
            self.sct = mss.mss()
            return self.sct.monitors[1]
        self.mon = await self._call(setup)
        self.step = max(1, math.ceil(self.mon["width"] / self.max_width))
        self.w, self.h = (self.mon["width"] // self.step) & ~1, (self.mon["height"] // self.step) & ~1
        from ..osinfo import IS_WINDOWS

        if IS_WINDOWS:
            from . import dxgi

            if dxgi.available() and await self._call(self._start_dxgi):
                self.w, self.h = self.dxgi.w, self.dxgi.h  # sharper scaling than mss's whole steps
                self._dxgi_ok = True
            if self.on_audio is not None:
                self._start_loopback()
        if _LEGACY_STALLED:
            self.use_screencapture()

    def use_screencapture(self) -> bool:
        """macOS: switch to `screencapture` (ScreenCaptureKit) after mss stalled. The stuck capture thread is
        left behind with its executor; frames continue on a fresh one. False if not possible or already done."""
        global _LEGACY_STALLED
        from ..osinfo import IS_MAC

        if not IS_MAC or self.fallback or self.sck is not None:
            return False
        try:
            import PIL  # noqa: F401  (decodes the JPEG frames)
        except ImportError:
            return False
        import tempfile

        _LEGACY_STALLED = True
        self.fallback = True
        self.sct = None
        self._ex.shutdown(wait=False)
        self._ex = ThreadPoolExecutor(1, thread_name_prefix="screen-grab")
        fd, self._shot = tempfile.mkstemp(prefix="lapwing-frame-", suffix=".jpg")
        os.close(fd)
        return True

    def _grab_screencapture(self) -> bytes:
        import subprocess

        from PIL import Image

        subprocess.run(["screencapture", "-x", "-t", "jpg", self._shot], check=True, timeout=5,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        with Image.open(self._shot) as im:
            im.draft("RGB", (self.w, self.h))  # decode straight at 1/2, 1/4… size
            im = im.convert("RGB")
            if im.size != (self.w, self.h):
                im = im.resize((self.w, self.h))
            return im.convert("RGBA").tobytes("raw", "BGRA")

    def _grab_sck(self) -> bytes:
        """The newest ScreenCaptureKit frame. Returns the same bytes object while nothing changed, so the
        publisher's change check is an identity check. Restarts capture if it stopped (e.g. display sleep)."""
        if self.sck.error is not None:
            self.sck.stop()
            from . import sck

            cap = sck.ScreenCapture(self.max_width, max_fps=CONTROL_FPS, on_audio=self.on_audio)
            try:
                cap.start(timeout=2.0)
            except sck.CaptureError as e:
                raise ScreenUnavailable(str(e)) from e
            if (cap.w, cap.h) != (self.w, self.h):  # display changed size: the publisher must restart
                cap.stop()
                raise ScreenUnavailable("display size changed")
            self.sck = cap
        _, frame = self.sck.latest()
        if frame is None:
            raise ScreenUnavailable("no frame yet")
        return frame

    def _start_dxgi(self, quiet: bool = False) -> bool:
        """Windows: start Desktop Duplication (GPU copy, only changed frames, ~2 ms per frame)."""
        from . import dxgi

        m = self.mon
        cap = dxgi.DesktopCapture(self.max_width, m["left"], m["top"], m["width"], m["height"])
        try:
            cap.start(timeout=1.5)
        except dxgi.CaptureError as e:
            if not quiet:
                log.warning("screen capture: Desktop Duplication unavailable (%s); using the older capture", e)
            return False
        if self.w and (cap.w, cap.h) != (self.w, self.h) and self._dxgi_ok:
            cap.close()  # display changed size since the stream started; the older capture copes with that
            return False
        self.dxgi = cap
        return True

    def _grab_dxgi(self) -> bytes | bytearray | None:
        """Windows: a Desktop Duplication frame, or None to use the older capture for this frame (lock screen,
        or Desktop Duplication failed; then it's retried every few seconds)."""
        import time

        if self.dxgi is None:
            if not self._dxgi_ok or time.monotonic() < self._dxgi_retry or self.lock_view:
                return None
            from .. import win

            if win.is_locked() or not self._start_dxgi(quiet=True):
                self._dxgi_retry = time.monotonic() + 5
                return None
            log.info("screen capture: Desktop Duplication is back")
        if self.dxgi.locked():
            return None  # the lock screen: the older capture fails there and shows the lock-screen view
        from . import dxgi

        try:
            frame = self.dxgi.grab()
        except dxgi.CaptureError as e:
            log.info("screen capture: Desktop Duplication stopped (%s); using the older capture for now", e)
            self.dxgi.close()
            self.dxgi = None
            self._dxgi_retry = time.monotonic() + 5
            return None
        self.lock_view = False
        return frame

    def _grab(self) -> bytes:
        frame = self._grab_screen()
        return frame if self.lock_view else self._hide(frame)

    def _hide(self, frame: bytes) -> bytes:
        """Black out windows of apps hidden from a paired phone (policy.py). Every phone watching sees the same
        stream, so an app any phone may not see is hidden from all. Unchanged input gives the same object back,
        so a still screen still costs nothing to send."""
        from .. import appwin, policy

        if not policy.screen_policies():
            return frame
        layers = appwin.hidden_layers(policy.screen_app_level)
        if not layers:
            return frame
        if frame is self._hid[0] and layers == self._hid[1]:
            return self._hid[2]
        img = np.frombuffer(frame, np.uint8).reshape(self.h, self.w, 4).copy()
        m = self.mon
        appwin.black_out(img, layers, (m["left"], m["top"], m["width"], m["height"]))
        out = img.tobytes()
        self._hid = (frame, layers, out)
        return out

    def _grab_screen(self) -> bytes:
        if self.sck is not None:
            return self._grab_sck()
        if self.fallback:
            return self._grab_screencapture()
        if self.lock_view:  # still locked? the helper says so (and is cheaper than a failing capture)
            frame = self._lock_frame()
            if frame is not None:
                return frame
        if self._dxgi_ok and (frame := self._grab_dxgi()) is not None:
            return frame
        if self.sct is None:  # reopened after a failure: the old one may hold a dead screen handle
            self.sct = mss.mss()
        try:
            raw = np.asarray(self.sct.grab(self.mon))                           # BGRA, HxWx4
        except mss.exception.ScreenShotError as e:
            self.sct.close()
            self.sct = None
            frame = self._lock_frame()  # Windows lock screen: only the unlock helper (if enabled) can see it
            if frame is not None:
                return frame
            raise ScreenUnavailable(str(e)) from e
        self.lock_view = False
        if self.step == 1 and raw.shape[:2] == (self.h, self.w):
            return raw.tobytes()  # already BGRA at the stream size
        small = raw[::self.step, ::self.step][:self.h, :self.w]  # downscale
        if small.shape[:2] != (self.h, self.w):  # stream size set by Desktop Duplication: match it exactly
            fh, fw = raw.shape[:2]
            small = raw[np.arange(self.h) * fh // self.h][:, np.arange(self.w) * fw // self.w]
        return np.ascontiguousarray(small).tobytes()

    def _lock_frame(self) -> bytes | None:
        """The lock screen from the unlock helper, scaled to the stream size; None if it isn't available."""
        from ..osinfo import IS_WINDOWS

        self.lock_view = False
        if not IS_WINDOWS:
            return None
        from .. import unlock

        if self.unlock is None:
            if not unlock.available():
                return None
            self.unlock = unlock.Bridge()
        try:
            r = self.unlock.frame()
        except OSError:
            return None
        if not isinstance(r, tuple):
            return None
        _, fw, fh, px = r
        arr = np.frombuffer(px, np.uint8).reshape(fh, fw, 4)
        ys, xs = np.arange(self.h) * fh // self.h, np.arange(self.w) * fw // self.w
        frame = np.ascontiguousarray(arr[ys][:, xs])  # BGRA, like every other frame
        frame[..., 3] = 255
        self.lock_view = True
        return frame.tobytes()

    async def frame(self) -> bytes:
        return await self._call(self._grab)

    @property
    def has_audio(self) -> bool:
        return self.on_audio is not None and (
            (self.sck is not None and self.sck.on_audio is not None) or self.loopback is not None)

    def _start_loopback(self) -> None:
        """Windows: capture what the speakers play (WASAPI loopback)."""
        from . import winaudio

        if not winaudio.available():
            log.info("screen capture: no computer sound (the soundcard package isn't installed)")
            return
        try:
            self.loopback = winaudio.Loopback(self.on_audio)
            self.loopback.start()
        except Exception as e:  # no output device, driver trouble: stream without sound
            log.warning("screen capture: no computer sound (%s)", e)
            self.loopback = None

    def close(self) -> None:
        if self.loopback is not None:
            self.loopback.stop()
        if self.sck is not None:
            self.sck.stop()
        if self.dxgi is not None:
            self._ex.submit(self.dxgi.close)  # on the capture thread, which made it
        if self.sct is not None:
            self._ex.submit(self.sct.close)
        self._ex.shutdown(wait=False)
        if self._shot:
            try:
                os.remove(self._shot)
            except OSError:
                pass


# A software H.264 encoder (OpenH264: Windows PCs whose GPU encoder WebRTC can't use, e.g. AMD) can't keep up with
# a busy screen at 1920 px: on a Ryzen 5 3500U it took 30-55 ms a frame and fell to 3-8 fps ("limited by cpu").
# WebRTC keeps a screen share's resolution whatever the degradation preference, so the stream itself steps down
# to this width (2.25x fewer pixels) after two CPU-limited samples in a row, and remembers it for next time.
SOFTWARE_MAX_WIDTH = 1280
CPU_STRIKES = 2
STREAM_STATE = os.path.join(os.path.expanduser("~"), ".deskpilot", "stream.json")


def learned_width() -> int | None:
    """The width an earlier stream settled on (its encoder couldn't keep up at full size), if any."""
    try:
        with open(STREAM_STATE) as f:
            w = json.load(f).get("max_width")
        return int(w) if w else None
    except (OSError, ValueError, TypeError, AttributeError):
        return None


def remember_width(width: int) -> None:
    try:
        os.makedirs(os.path.dirname(STREAM_STATE), exist_ok=True)
        with open(STREAM_STATE, "w") as f:
            json.dump({"max_width": width}, f)
    except OSError as e:
        log.debug("screen stream: couldn't remember the width (%s)", e)


async def _log_stats(track: rtc.LocalVideoTrack,
                     on_sample: Callable[[bool, str], None] = lambda _hw, _limit: None) -> None:
    """Every STATS_EVERY_S, log what the encoder is really doing: which encoder (hardware or software),
    resolution, fps, bitrate, encode time per frame and round-trip time; and tell on_sample(hardware, limit).
    Ends with the track."""
    prev_bytes, prev_t = 0, None
    while True:
        await asyncio.sleep(STATS_EVERY_S)
        try:
            stats = await track.get_stats()
        except Exception as e:  # track gone or stats unsupported: stop quietly
            log.debug("screen stream: stats unavailable (%s)", e)
            return
        out = next((s.outbound_rtp for s in stats if s.HasField("outbound_rtp")), None)
        rtt = next((s.remote_inbound_rtp.remote_inbound.round_trip_time for s in stats
                    if s.HasField("remote_inbound_rtp")), None)
        if out is None:
            continue
        o, now = out.outbound, asyncio.get_running_loop().time()
        kbps = (out.sent.bytes_sent - prev_bytes) * 8 / 1000 / (now - prev_t) if prev_t else 0
        prev_bytes, prev_t = out.sent.bytes_sent, now
        enc_ms = o.total_encode_time / o.frames_encoded * 1000 if o.frames_encoded else 0
        limit = o.DESCRIPTOR.fields_by_name["quality_limitation_reason"].enum_type.values_by_number.get(
            o.quality_limitation_reason)
        limit = limit.name.removeprefix("LIMITATION_").lower() if limit else "none"
        log.info("screen stream: %s %s %dx%d %.0f fps %.0f kbps, encode %.1f ms/frame%s%s",
                 o.encoder_implementation or "?", "hardware" if o.power_efficient_encoder else "software",
                 o.frame_width, o.frame_height, o.frames_per_second, kbps, enc_ms,
                 f", rtt {rtt * 1000:.0f} ms" if rtt else "",
                 f", limited by {limit}" if limit != "none" else "")
        on_sample(bool(o.power_efficient_encoder), limit)


class ScreenPublisher:
    def __init__(self, server_url: str, device_token: str, fps: int = 10, max_width: int = 1920,
                 remote_control: bool = True, audio: bool = True,
                 phone_keys: Callable[[str], PairKeys | None] = lambda _pid: None,
                 on_media_key: Callable[[str], None] = lambda _k: None,
                 on_denied: Callable[[str | None, str], None] = lambda _p, _a: None):
        self.server_url = server_url.rstrip("/")
        self.on_denied = on_denied  # take-over input the phone's rules refused (the agent counts these)
        self.device_token = device_token
        self.fps = fps
        # a software encoder that couldn't keep up before: start at the width it settled on
        learned = learned_width()
        self.max_width = min(max_width, learned) if learned else max_width
        self._cpu_strikes = 0
        self.remote_control = remote_control
        self.audio = audio  # stream the computer's sound too
        # End-to-end encryption: video frames use a fresh random key per streaming session (sent to the
        # phones over their own encrypted channels by on_media_key); take-over input is sealed per phone.
        self.phone_keys = phone_keys
        self.on_media_key = on_media_key
        self.media_key: str | None = None
        self._task: asyncio.Task | None = None
        self._viewers = 0
        self._last_start = 0.0
        self._bg: set[asyncio.Task] = set()

    def _on_sample(self, hardware: bool, limit: str) -> None:
        """A software encoder limited by the CPU twice in a row: step down to SOFTWARE_MAX_WIDTH (once)."""
        self._cpu_strikes = self._cpu_strikes + 1 if (not hardware and limit == "cpu") else 0
        if self._cpu_strikes >= CPU_STRIKES and self.max_width > SOFTWARE_MAX_WIDTH:
            self._cpu_strikes = 0
            self.max_width = SOFTWARE_MAX_WIDTH
            remember_width(SOFTWARE_MAX_WIDTH)
            log.info("screen stream: the software encoder can't keep up at full size; continuing at %d px wide",
                     SOFTWARE_MAX_WIDTH)
            self.restart()

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def start(self) -> None:
        self._viewers += 1
        self._last_start = asyncio.get_running_loop().time()
        # If a previous stream is still shutting down, _run's finally restarts it for this viewer.
        if not self.running:
            self._task = asyncio.create_task(self._run())

    def restart(self) -> None:
        """Reconnect with current settings (e.g. encryption just got enabled). Viewers stay subscribed."""
        if self.running and self._task:
            self._task.cancel()  # _run's finally starts a fresh stream while viewers > 0

    def stop(self) -> None:
        self._viewers = max(0, self._viewers - 1)
        if self._viewers == 0 and self._task:
            self._task.cancel()

    @staticmethod
    async def _publish_audio(room: rtc.Room, q: asyncio.Queue, tasks: list[asyncio.Task]):
        """Send the computer's sound as a screen-share audio track (end-to-end encrypted like the video)."""
        source = rtc.AudioSource(AUDIO_RATE, AUDIO_CHANNELS)
        track = rtc.LocalAudioTrack.create_audio_track("screen-audio", source)
        pub = await room.local_participant.publish_track(
            track, rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_SCREENSHARE_AUDIO))

        async def pump() -> None:
            while True:
                pcm, n = await q.get()
                await source.capture_frame(rtc.AudioFrame(pcm, AUDIO_RATE, AUDIO_CHANNELS, n))

        tasks.append(asyncio.create_task(pump()))
        log.info("screen stream: sending the computer's sound too")
        return pub

    async def _token(self) -> tuple[str, str]:
        async with httpx.AsyncClient(timeout=10) as c:
            r = await c.post(f"{self.server_url}/api/device/livekit/token",
                             headers={"Authorization": f"Bearer {self.device_token}"})
            r.raise_for_status()
            d = r.json()
            return d["url"], d["token"]

    def _spawn(self, coro) -> None:
        t = asyncio.create_task(coro)
        self._bg.add(t)
        t.add_done_callback(self._bg.discard)

    async def _run(self) -> None:
        url, token = await self._token()
        room = rtc.Room()
        # New key for every session, so a phone removed since the last one can't watch this one.
        # LiveKit's servers only ever see ciphertext video. (hex: the Flutter SDK uses the string's bytes)
        self.media_key = os.urandom(32).hex()
        self.on_media_key(self.media_key)
        options = rtc.RoomOptions(encryption=rtc.E2EEOptions(
            key_provider_options=rtc.KeyProviderOptions(shared_key=self.media_key.encode())))
        identities: dict[str, str] = {}  # phone id -> its LiveKit identity, learned from its input
        me = asyncio.current_task()

        # The computer's sound: captured on a capture thread, handed to the event loop, sent as a second track.
        # A small queue that drops the oldest audio when it falls behind, so sound never lags far behind video.
        loop = asyncio.get_running_loop()
        audio_q: asyncio.Queue[tuple[bytes, int]] = asyncio.Queue(maxsize=AUDIO_QUEUE)

        def _queue_audio(pcm: bytes, n: int) -> None:
            if audio_q.full():
                audio_q.get_nowait()
            audio_q.put_nowait((pcm, n))

        def on_audio(pcm: bytes, n: int) -> None:  # capture thread
            with contextlib.suppress(RuntimeError):  # the loop closed while a buffer was on its way
                loop.call_soon_threadsafe(_queue_audio, pcm, n)

        grabber = _Grabber(self.max_width, on_audio=on_audio if self.audio else None)
        try:
            await grabber.open()
        except TimeoutError:
            log.warning("screen stream: screen capture isn't responding — is Screen Recording allowed for "
                        "Lapwing (System Settings → Privacy & Security → Screen Recording)?")
            grabber.close()
            return
        mon, w, h = grabber.mon, grabber.w, grabber.h
        placeholder = np.full((h, w, 4), (28, 24, 24, 255), np.uint8).tobytes()  # dark grey (BGRA)

        def publish_state(state: dict, only: str | None = None) -> None:
            # one sealed copy per phone; each phone opens only the one addressed to it
            for pid in ([only] if only else list(identities)):
                k = self.phone_keys(pid)
                if k is None:
                    continue
                data = json.dumps({"to": pid, "c": k.seal_json(state, "d2p", input_channel=True)})
                dest = [identities[pid]] if pid in identities else []
                self._spawn(room.local_participant.publish_data(data, reliable=True, topic=STATE_TOPIC,
                                                                destination_identities=dest))

        from .. import policy

        control = RemoteControl(Display(mon["left"], mon["top"], mon["width"], mon["height"]),
                                enabled=self.remote_control, on_state=publish_state,
                                guard=policy.input_blocked,  # each phone's app rules (see policy.py)
                                on_blocked=self.on_denied)

        @room.on("data_received")
        def _on_data(packet: rtc.DataPacket) -> None:
            # Only phones and browsers (tokens minted for the signed-in user) and guests let in at the computer
            # (tokens for an invite) may drive it; and only with a key this computer knows (below).
            who = packet.participant.identity if packet.participant else ""
            if packet.topic != INPUT_TOPIC or not who.startswith(("phone-", "guest-")):
                return
            try:  # input must be sealed by a paired phone; anything else is ignored
                outer = json.loads(packet.data)
                pid = str(outer.get("f", ""))
                k = self.phone_keys(pid)
                if k is None:
                    raise ValueError("unknown phone")
                event = k.open_json(str(outer.get("c", "")), "p2d", input_channel=True)
            except (ValueError, UnicodeDecodeError, AttributeError) as e:
                log.warning("e2ee: dropped input (%s)", e)
                return
            identities[pid] = who
            if event.get("t") == "unlock":  # sealed for the unlock helper with the phone's unlock key
                if control.active and grabber.unlock is not None:
                    asyncio.get_running_loop().run_in_executor(None, forward_unlock, str(event.get("c", "")))
                return
            if event.get("t") in ("ctl", "hello"):
                control.on_state = lambda st, p=pid: publish_state(st, only=p)
            control.handle(json.dumps(event), pid)

        def forward_unlock(box: str) -> None:
            from ..unlock import INPUT_REPLIES

            try:
                r = grabber.unlock.input(box)
            except OSError as e:
                log.warning("unlock: helper unreachable (%s)", e)
                return
            if r != 0:
                log.warning("unlock: input %s", INPUT_REPLIES.get(r, r))

        def report_lock(locked: bool) -> None:
            """Tell the phones whether they see the lock screen, and whether the unlock helper is there (then
            they seal input with their unlock key, or suggest turning it on)."""
            state = {"locked": locked,
                     "unlock": locked and (grabber.unlock is not None or _unlock_available())}  # only when locked
            if state == control.extra:
                return
            if locked != control.extra.get("locked", False):
                log.info("screen stream: %s", "showing the lock screen" if grabber.lock_view
                         else "locked (unlock from phone is off)" if locked else "unlocked")
            control.extra = state
            publish_state(control.state())

        leave_timer: list[asyncio.TimerHandle] = []

        def _stop_if_still_empty() -> None:
            # Safety net: the phone vanished without sending stream.stop and didn't come back → stop publishing.
            # Skip it if a viewer asked to start moments ago: they just haven't joined the room yet.
            just_started = asyncio.get_running_loop().time() - self._last_start < 20
            if not room.remote_participants and me and not me.done() and not just_started:
                log.info("screen stream: the phone didn't come back; stopping")
                self._viewers = 0
                me.cancel()

        @room.on("participant_disconnected")
        def _on_leave(_p: rtc.RemoteParticipant) -> None:
            control.stop()
            if not room.remote_participants and not leave_timer:
                # A phone that lost its network (lift, tunnel, Wi-Fi handover) rejoins by itself: keep the stream
                # up for a while so the picture comes straight back instead of starting over.
                leave_timer.append(asyncio.get_running_loop().call_later(LEAVE_GRACE_S, _stop_if_still_empty))

        @room.on("participant_connected")
        def _on_join(_p: rtc.RemoteParticipant) -> None:
            while leave_timer:
                leave_timer.pop().cancel()

        closing = False

        @room.on("disconnected")
        def _on_disconnected(*reason) -> None:
            # LiveKit gave up reconnecting (network gone for a while). End this stream; `finally` starts a fresh
            # one (new connection, new video key) while a phone still wants to watch.
            if not closing and me and not me.done():
                log.warning("screen stream: lost the LiveKit connection (%s); starting over",
                            reason[0] if reason else "?")
                me.cancel()

        pub = audio_pub = None
        audio_tasks: list[asyncio.Task] = []
        try:
            await room.connect(url, token, options)
            log.info("screen stream: connected to LiveKit room %s (end-to-end encrypted)", room.name)

            source = rtc.VideoSource(w, h, is_screencast=True)
            track = rtc.LocalVideoTrack.create_video_track("screen", source)
            # protobuf message: nested fields must be set at construction (can't assign later).
            # H.264 so the GPU's encoder does the work (VideoToolbox on Mac, NVENC etc. on Windows; software
            # where there's none), and phones decode it in hardware too. Screen content: keep text sharp and
            # drop frames under pressure rather than blur.
            opts = rtc.TrackPublishOptions(
                source=rtc.TrackSource.SOURCE_SCREENSHARE,
                video_codec=rtc.VideoCodec.H264,
                simulcast=False,  # one phone at a time: no point encoding extra low-res copies of the screen
                video_encoder=rtc.VideoEncoderBackend.ENCODER_BACKEND_AUTO,
                degradation_preference=rtc.DegradationPreference.MAINTAIN_RESOLUTION,
                video_encoding=rtc.VideoEncoding(max_framerate=max(self.fps, CONTROL_FPS), max_bitrate=MAX_BITRATE),
            )
            pub = await room.local_participant.publish_track(track, opts)
            self._spawn(_log_stats(track, self._on_sample))
            if grabber.has_audio:
                audio_pub = await self._publish_audio(room, audio_q, audio_tasks)
            # phones ask for the screen size / control state with "hello" once they've joined

            last: bytes | None = None
            idle = 0
            stalled = unavailable = False
            while True:
                fps = CONTROL_FPS if control.active else self.fps
                t0 = asyncio.get_running_loop().time()
                try:
                    buf = await grabber.frame()
                except TimeoutError:
                    if grabber.use_screencapture():
                        log.warning("screen stream: capture stalled; switching to the screencapture tool")
                        continue
                    if not stalled:
                        log.warning("screen stream: capture stalled; is Screen Recording allowed for Lapwing?")
                    stalled = True
                    continue
                except ScreenUnavailable as e:
                    # Keep the stream (and the phone's view) alive with a placeholder; the real screen
                    # comes back by itself once it's readable again (e.g. after unlocking at the PC).
                    if not unavailable:
                        log.info("screen stream: screen can't be captured (locked?), sending a placeholder "
                                 "until it's back (%s)", e)
                    unavailable, last = True, None
                    report_lock(True)
                    source.capture_frame(rtc.VideoFrame(w, h, rtc.VideoBufferType.BGRA, placeholder))
                    await asyncio.sleep(1 / UNAVAILABLE_FPS)
                    continue
                if unavailable:
                    log.info("screen stream: screen is readable again")
                stalled = unavailable = False
                if grabber.lock_view:
                    fps = min(fps, LOCK_SCREEN_FPS)
                report_lock(grabber.lock_view)

                # Adaptive: when the screen is static, send ~2 fps instead of full rate
                if buf == last:
                    idle += 1
                else:
                    idle, last = 0, buf
                if idle == 0 or idle % max(1, fps // 2) == 0:
                    source.capture_frame(rtc.VideoFrame(w, h, rtc.VideoBufferType.BGRA, buf))

                dt = asyncio.get_running_loop().time() - t0
                await asyncio.sleep(max(0.0, 1 / fps - dt))
        except asyncio.CancelledError:
            pass
        finally:
            closing = True  # our own disconnect below isn't a lost connection
            while leave_timer:
                leave_timer.pop().cancel()
            control.stop()
            grabber.close()
            for t in audio_tasks:
                t.cancel()
            if audio_pub is not None:
                with contextlib.suppress(Exception):
                    await room.local_participant.unpublish_track(audio_pub.sid)
            if pub is not None:
                await room.local_participant.unpublish_track(pub.sid)
            await room.disconnect()
            log.info("screen stream: stopped")
            if self._viewers > 0 and asyncio.current_task() is self._task:
                # A new viewer asked to start while this stream was shutting down
                self._task = asyncio.create_task(self._run())
