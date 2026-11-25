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
CONTROL_FPS = 20  # capture rate while the phone is driving, for responsive feedback
UNAVAILABLE_FPS = 1  # while the screen can't be captured (Windows lock screen): placeholder rate
LOCK_SCREEN_FPS = 5  # while showing the Windows lock screen through the unlock helper


def _unlock_available() -> bool:
    from ..osinfo import IS_WINDOWS

    if not IS_WINDOWS:
        return False
    from ..unlock import available

    return available()


class ScreenUnavailable(Exception):
    """The screen can't be captured right now. On Windows this is the lock screen (and UAC prompts): they
    run on a protected desktop that normal programs can't read."""


class _Grabber:
    """Screen capture on its own thread, so a stalled capture (e.g. while macOS is waiting on a
    Screen Recording permission prompt) can never freeze the agent's event loop — chat and approvals
    keep working. mss is used only from this one thread."""

    def __init__(self, max_width: int, timeout_s: float = 3.0):
        self._ex = ThreadPoolExecutor(1, thread_name_prefix="screen-grab")
        self.max_width = max_width
        self.timeout_s = timeout_s
        self.sct = None
        self.unlock = None  # Windows: unlock.Bridge to the lock-screen helper, once it's found
        self.lock_view = False  # the last frame came from the lock screen (through the helper)

    async def _call(self, fn):
        return await asyncio.wait_for(asyncio.get_running_loop().run_in_executor(self._ex, fn), self.timeout_s)

    async def open(self) -> None:
        def setup():
            self.sct = mss.mss()
            return self.sct.monitors[1]
        self.mon = await self._call(setup)
        self.step = max(1, math.ceil(self.mon["width"] / self.max_width))
        self.w, self.h = (self.mon["width"] // self.step) & ~1, (self.mon["height"] // self.step) & ~1

    def _grab(self) -> bytes:
        if self.lock_view:  # still locked? the helper says so (and is cheaper than a failing capture)
            frame = self._lock_frame()
            if frame is not None:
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
        frame = raw[::self.step, ::self.step][:self.h, :self.w][..., [2, 1, 0, 3]]  # downscale + BGRA→RGBA
        return np.ascontiguousarray(frame).tobytes()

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
        frame = np.ascontiguousarray(arr[ys][:, xs][..., [2, 1, 0, 3]])
        frame[..., 3] = 255
        self.lock_view = True
        return frame.tobytes()

    async def frame(self) -> bytes:
        return await self._call(self._grab)

    def close(self) -> None:
        if self.sct is not None:
            self._ex.submit(self.sct.close)
        self._ex.shutdown(wait=False)


class ScreenPublisher:
    def __init__(self, server_url: str, device_token: str, fps: int = 10, max_width: int = 1920,
                 remote_control: bool = True,
                 phone_keys: Callable[[str], PairKeys | None] = lambda _pid: None,
                 on_media_key: Callable[[str], None] = lambda _k: None):
        self.server_url = server_url.rstrip("/")
        self.device_token = device_token
        self.fps = fps
        self.max_width = max_width
        self.remote_control = remote_control
        # End-to-end encryption: video frames use a fresh random key per streaming session (sent to the
        # phones over their own encrypted channels by on_media_key); take-over input is sealed per phone.
        self.phone_keys = phone_keys
        self.on_media_key = on_media_key
        self.media_key: str | None = None
        self._task: asyncio.Task | None = None
        self._viewers = 0
        self._last_start = 0.0
        self._bg: set[asyncio.Task] = set()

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

        grabber = _Grabber(self.max_width)
        try:
            await grabber.open()
        except TimeoutError:
            log.warning("screen stream: screen capture isn't responding — is Screen Recording allowed for "
                        "Lapwing (System Settings → Privacy & Security → Screen Recording)?")
            grabber.close()
            return
        mon, w, h = grabber.mon, grabber.w, grabber.h
        placeholder = np.full((h, w, 4), (24, 24, 28, 255), np.uint8).tobytes()  # dark grey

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

        control = RemoteControl(Display(mon["left"], mon["top"], mon["width"], mon["height"]),
                                enabled=self.remote_control, on_state=publish_state)

        @room.on("data_received")
        def _on_data(packet: rtc.DataPacket) -> None:
            # Only phones (tokens minted for the signed-in user) may drive the Mac.
            who = packet.participant.identity if packet.participant else ""
            if packet.topic != INPUT_TOPIC or not who.startswith("phone-"):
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
            control.handle(json.dumps(event))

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

        @room.on("participant_disconnected")
        def _on_leave(_p: rtc.RemoteParticipant) -> None:
            control.stop()
            # Safety net: phone vanished without sending stream.stop → stop publishing.
            # Skip it if a viewer asked to start moments ago: they just haven't joined the room yet.
            just_started = asyncio.get_running_loop().time() - self._last_start < 20
            if not room.remote_participants and me and not just_started:
                self._viewers = 0
                me.cancel()

        pub = None
        try:
            await room.connect(url, token, options)
            log.info("screen stream: connected to LiveKit room %s (end-to-end encrypted)", room.name)

            source = rtc.VideoSource(w, h)
            track = rtc.LocalVideoTrack.create_video_track("screen", source)
            # protobuf message: nested fields must be set at construction (can't assign later)
            opts = rtc.TrackPublishOptions(
                source=rtc.TrackSource.SOURCE_SCREENSHARE,
                video_encoding=rtc.VideoEncoding(max_framerate=max(self.fps, CONTROL_FPS), max_bitrate=3_000_000),
            )
            pub = await room.local_participant.publish_track(track, opts)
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
                    source.capture_frame(rtc.VideoFrame(w, h, rtc.VideoBufferType.RGBA, placeholder))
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
                    source.capture_frame(rtc.VideoFrame(w, h, rtc.VideoBufferType.RGBA, buf))

                dt = asyncio.get_running_loop().time() - t0
                await asyncio.sleep(max(0.0, 1 / fps - dt))
        except asyncio.CancelledError:
            pass
        finally:
            control.stop()
            grabber.close()
            if pub is not None:
                await room.local_participant.unpublish_track(pub.sid)
            await room.disconnect()
            log.info("screen stream: stopped")
            if self._viewers > 0 and asyncio.current_task() is self._task:
                # A new viewer asked to start while this stream was shutting down
                self._task = asyncio.create_task(self._run())
