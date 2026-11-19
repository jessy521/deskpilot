"""Publish the main display to LiveKit as a screenshare track.

Started on `stream.start` from the phone and stopped on `stream.stop`, so the
Mac only spends CPU/bandwidth while someone is watching.

macOS: the first run triggers the "Screen Recording" permission prompt for the
terminal / Python binary (System Settings → Privacy & Security → Screen Recording).
"""
from __future__ import annotations

import asyncio
import logging
import math

import httpx
import mss
import numpy as np
from livekit import rtc

log = logging.getLogger(__name__)


class ScreenPublisher:
    def __init__(self, server_url: str, device_token: str, fps: int = 10, max_width: int = 1280):
        self.server_url = server_url.rstrip("/")
        self.device_token = device_token
        self.fps = fps
        self.max_width = max_width
        self._task: asyncio.Task | None = None
        self._viewers = 0

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def start(self) -> None:
        self._viewers += 1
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

    async def _run(self) -> None:
        url, token = await self._token()
        room = rtc.Room()
        me = asyncio.current_task()

        @room.on("participant_disconnected")
        def _on_leave(_p: rtc.RemoteParticipant) -> None:
            # Safety net: phone vanished without sending stream.stop → stop publishing
            if not room.remote_participants and me:
                self._viewers = 0
                me.cancel()

        await room.connect(url, token)
        log.info("screen stream: connected to LiveKit room %s", room.name)

        with mss.mss() as sct:
            mon = sct.monitors[1]
            step = max(1, math.ceil(mon["width"] / self.max_width))
            w, h = (mon["width"] // step) & ~1, (mon["height"] // step) & ~1

            source = rtc.VideoSource(w, h)
            track = rtc.LocalVideoTrack.create_video_track("screen", source)
            # protobuf message: nested fields must be set at construction (can't assign later)
            opts = rtc.TrackPublishOptions(
                source=rtc.TrackSource.SOURCE_SCREENSHARE,
                video_encoding=rtc.VideoEncoding(max_framerate=self.fps, max_bitrate=1_500_000),
            )
            pub = await room.local_participant.publish_track(track, opts)

            interval = 1 / self.fps
            last: bytes | None = None
            idle = 0
            try:
                while True:
                    t0 = asyncio.get_running_loop().time()
                    raw = np.asarray(sct.grab(mon))                    # BGRA, HxWx4
                    frame = raw[::step, ::step][:h, :w][..., [2, 1, 0, 3]]  # downscale + BGRA→RGBA
                    buf = np.ascontiguousarray(frame).tobytes()

                    # Adaptive: when the screen is static, send ~2 fps instead of full rate
                    if buf == last:
                        idle += 1
                    else:
                        idle, last = 0, buf
                    if idle == 0 or idle % max(1, self.fps // 2) == 0:
                        source.capture_frame(rtc.VideoFrame(w, h, rtc.VideoBufferType.RGBA, buf))

                    dt = asyncio.get_running_loop().time() - t0
                    await asyncio.sleep(max(0.0, interval - dt))
            except asyncio.CancelledError:
                pass
            finally:
                await room.local_participant.unpublish_track(pub.sid)
                await room.disconnect()
                log.info("screen stream: stopped")
