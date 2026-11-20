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

import httpx
import mss
import numpy as np
from livekit import rtc

from .control import Display, RemoteControl

log = logging.getLogger(__name__)

INPUT_TOPIC = "input"
STATE_TOPIC = "input_state"
CONTROL_FPS = 20  # capture rate while the phone is driving, for responsive feedback


class ScreenPublisher:
    def __init__(self, server_url: str, device_token: str, fps: int = 10, max_width: int = 1920,
                 remote_control: bool = True):
        self.server_url = server_url.rstrip("/")
        self.device_token = device_token
        self.fps = fps
        self.max_width = max_width
        self.remote_control = remote_control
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
        me = asyncio.current_task()

        with mss.mss() as sct:
            mon = sct.monitors[1]
            step = max(1, math.ceil(mon["width"] / self.max_width))
            w, h = (mon["width"] // step) & ~1, (mon["height"] // step) & ~1

            def publish_state(state: dict) -> None:
                self._spawn(room.local_participant.publish_data(json.dumps(state), reliable=True, topic=STATE_TOPIC))

            control = RemoteControl(Display(mon["left"], mon["top"], mon["width"], mon["height"]),
                                    enabled=self.remote_control, on_state=publish_state)

            @room.on("data_received")
            def _on_data(packet: rtc.DataPacket) -> None:
                # Only phones (tokens minted for the signed-in user) may drive the Mac.
                who = packet.participant.identity if packet.participant else ""
                if packet.topic == INPUT_TOPIC and who.startswith("phone-"):
                    control.handle(packet.data)

            @room.on("participant_disconnected")
            def _on_leave(_p: rtc.RemoteParticipant) -> None:
                control.stop()
                # Safety net: phone vanished without sending stream.stop → stop publishing.
                # Skip it if a viewer asked to start moments ago: they just haven't joined the room yet.
                just_started = asyncio.get_running_loop().time() - self._last_start < 20
                if not room.remote_participants and me and not just_started:
                    self._viewers = 0
                    me.cancel()

            await room.connect(url, token)
            log.info("screen stream: connected to LiveKit room %s", room.name)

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
            try:
                while True:
                    fps = CONTROL_FPS if control.active else self.fps
                    t0 = asyncio.get_running_loop().time()
                    raw = np.asarray(sct.grab(mon))                    # BGRA, HxWx4
                    frame = raw[::step, ::step][:h, :w][..., [2, 1, 0, 3]]  # downscale + BGRA→RGBA
                    buf = np.ascontiguousarray(frame).tobytes()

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
                await room.local_participant.unpublish_track(pub.sid)
                await room.disconnect()
                log.info("screen stream: stopped")
                if self._viewers > 0 and asyncio.current_task() is self._task:
                    # A new viewer asked to start while this stream was shutting down
                    self._task = asyncio.create_task(self._run())
