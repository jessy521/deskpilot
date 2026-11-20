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
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

import httpx
import mss
import numpy as np
from livekit import rtc

from ..e2ee import DeviceKeys
from .control import Display, RemoteControl

log = logging.getLogger(__name__)

INPUT_TOPIC = "input"
STATE_TOPIC = "input_state"
CONTROL_FPS = 20  # capture rate while the phone is driving, for responsive feedback


class _Grabber:
    """Screen capture on its own thread, so a stalled capture (e.g. while macOS is waiting on a
    Screen Recording permission prompt) can never freeze the agent's event loop — chat and approvals
    keep working. mss is used only from this one thread."""

    def __init__(self, max_width: int, timeout_s: float = 3.0):
        self._ex = ThreadPoolExecutor(1, thread_name_prefix="screen-grab")
        self.max_width = max_width
        self.timeout_s = timeout_s
        self.sct = None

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
        raw = np.asarray(self.sct.grab(self.mon))                               # BGRA, HxWx4
        frame = raw[::self.step, ::self.step][:self.h, :self.w][..., [2, 1, 0, 3]]  # downscale + BGRA→RGBA
        return np.ascontiguousarray(frame).tobytes()

    async def frame(self) -> bytes:
        return await self._call(self._grab)

    def close(self) -> None:
        if self.sct is not None:
            self._ex.submit(self.sct.close)
        self._ex.shutdown(wait=False)


class ScreenPublisher:
    def __init__(self, server_url: str, device_token: str, fps: int = 10, max_width: int = 1920,
                 remote_control: bool = True, keys: Callable[[], DeviceKeys | None] = lambda: None):
        self.server_url = server_url.rstrip("/")
        self.device_token = device_token
        self.fps = fps
        self.max_width = max_width
        self.remote_control = remote_control
        self.keys = keys  # end-to-end keys, when set up: encrypt the video frames and the input channel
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
        keys = self.keys()
        room = rtc.Room()
        options = rtc.RoomOptions()
        if keys:  # LiveKit frame encryption: LiveKit's servers only ever see ciphertext video
            options = rtc.RoomOptions(encryption=rtc.E2EEOptions(
                key_provider_options=rtc.KeyProviderOptions(shared_key=keys.media_key.encode())))
        me = asyncio.current_task()

        grabber = _Grabber(self.max_width)
        try:
            await grabber.open()
        except TimeoutError:
            log.warning("screen stream: screen capture isn't responding — is Screen Recording allowed for "
                        "DeskPilot (System Settings → Privacy & Security → Screen Recording)?")
            grabber.close()
            return
        mon, w, h = grabber.mon, grabber.w, grabber.h

        def publish_state(state: dict) -> None:
            data = keys.seal_json(state, "d2p", input_channel=True) if keys else json.dumps(state)
            self._spawn(room.local_participant.publish_data(data, reliable=True, topic=STATE_TOPIC))

        control = RemoteControl(Display(mon["left"], mon["top"], mon["width"], mon["height"]),
                                enabled=self.remote_control, on_state=publish_state)

        @room.on("data_received")
        def _on_data(packet: rtc.DataPacket) -> None:
            # Only phones (tokens minted for the signed-in user) may drive the Mac.
            who = packet.participant.identity if packet.participant else ""
            if packet.topic != INPUT_TOPIC or not who.startswith("phone-"):
                return
            if keys is None:
                control.handle(packet.data)
                return
            try:  # with encryption on, unsealed or tampered input is ignored
                control.handle(json.dumps(keys.open_json(packet.data.decode(), "p2d", input_channel=True)))
            except (ValueError, UnicodeDecodeError) as e:
                log.warning("e2ee: dropped input (%s)", e)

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
            log.info("screen stream: connected to LiveKit room %s%s", room.name,
                     " (end-to-end encrypted)" if keys else "")

            source = rtc.VideoSource(w, h)
            track = rtc.LocalVideoTrack.create_video_track("screen", source)
            # protobuf message: nested fields must be set at construction (can't assign later)
            opts = rtc.TrackPublishOptions(
                source=rtc.TrackSource.SOURCE_SCREENSHARE,
                video_encoding=rtc.VideoEncoding(max_framerate=max(self.fps, CONTROL_FPS), max_bitrate=3_000_000),
            )
            pub = await room.local_participant.publish_track(track, opts)
            publish_state(control.state())  # tells the phone the screen size and whether control is allowed

            last: bytes | None = None
            idle = 0
            stalled = False
            while True:
                fps = CONTROL_FPS if control.active else self.fps
                t0 = asyncio.get_running_loop().time()
                try:
                    buf = await grabber.frame()
                except TimeoutError:
                    if not stalled:
                        log.warning("screen stream: capture stalled; is Screen Recording allowed for DeskPilot?")
                    stalled = True
                    continue
                stalled = False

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
