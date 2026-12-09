"""macOS screen capture with ScreenCaptureKit: the fast path for the live screen.

Compared with mss (CGWindowListCreateImage), ScreenCaptureKit
  * captures at full Retina resolution and scales on the GPU to the stream size (sharp text),
  * draws the mouse pointer into the frames,
  * only delivers a frame when something on screen changed (idle frames cost nothing),
  * takes ~1 ms per frame here instead of ~30 ms (and never hits mss's 30 s stalls on macOS 26).

Frames arrive on a private dispatch queue (no main run loop needed) and are kept as the latest BGRA
buffer; the publisher pulls the newest one at its own frame rate. Needs pyobjc-framework-ScreenCaptureKit,
-CoreMedia and -libdispatch; `available()` is False without them and the caller falls back to mss.
"""
from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable

log = logging.getLogger(__name__)

try:  # optional: only on macOS with the frameworks installed
    import CoreMedia as CM
    import dispatch
    import objc
    import Quartz as Q
    import ScreenCaptureKit as SC
except ImportError:  # pragma: no cover - depends on the platform
    SC = None


AUDIO_RATE = 48000
AUDIO_CHANNELS = 2


LAPWING_BUNDLE_PREFIX = "com.jessy521.deskpilot"  # the menu bar app (com.jessy521.deskpilot.mac)
APPS_EVERY_S = 2.0


def _content(timeout: float):
    """What can be captured: displays, and every app (also those without a window on screen right now)."""
    (content, err) = _wait(lambda h: SC.SCShareableContent
                           .getShareableContentExcludingDesktopWindows_onScreenWindowsOnly_completionHandler_(
                               False, False, h), timeout, "list displays")
    return None if err is not None else content


def _filter(content, display):
    """The display with every app ScreenCaptureKit lists, except Lapwing's menu bar app.

    That leaves out the privacy curtain. Its panels are marked sharingType = .none, which recent macOS no
    longer honours in ScreenCaptureKit (the viewer saw only black). Such windows aren't listed either, so
    they can't be excluded one by one; showing only the listed apps leaves them out, and Lapwing's own app
    is skipped by name in case it ever is listed. Returns (filter, the apps' process ids)."""
    apps = [a for a in (content.applications() or [])
            if not str(a.bundleIdentifier() or "").startswith(LAPWING_BUNDLE_PREFIX)]
    filt = SC.SCContentFilter.alloc().initWithDisplay_includingApplications_exceptingWindows_(display, apps, [])
    return filt, frozenset(int(a.processID()) for a in apps)


def available() -> bool:
    return SC is not None


class CaptureError(Exception):
    pass


def _wait(fn, timeout: float, what: str):
    """Call an async ScreenCaptureKit API that takes a completion handler, and wait for it."""
    done, box = threading.Event(), {}

    def handler(*args):
        box["args"] = args
        done.set()

    fn(handler)
    if not done.wait(timeout):
        raise CaptureError(f"{what}: no answer in {timeout:.0f} s (is Screen Recording allowed?)")
    return box["args"]


if SC is not None:
    class _Output(objc.lookUpClass("NSObject"), protocols=[objc.protocolNamed("SCStreamOutput"),
                                                           objc.protocolNamed("SCStreamDelegate")]):
        def initWithOwner_(self, owner):
            self = objc.super(_Output, self).init()
            if self is not None:
                self.owner = owner
            return self

        def stream_didOutputSampleBuffer_ofType_(self, _stream, sbuf, typ):
            if typ == SC.SCStreamOutputTypeScreen:
                self.owner._on_frame(sbuf)
            elif typ == SC.SCStreamOutputTypeAudio:
                self.owner._on_audio(sbuf)

        def stream_didStopWithError_(self, _stream, error):
            self.owner._on_stop(error)


class ScreenCapture:
    """Continuous capture of one display, scaled to `max_width` (keeping the aspect ratio, even sizes)."""

    def __init__(self, max_width: int, max_fps: int = 60,
                 on_audio: Callable[[bytes, int], None] | None = None):
        """`on_audio(pcm, samples)`: the computer's sound as 48 kHz stereo 16-bit interleaved PCM, called on a
        capture thread every ~20 ms (None: no audio)."""
        if SC is None:
            raise CaptureError("ScreenCaptureKit isn't available")
        self.max_width = max_width
        self.max_fps = max_fps
        self._lock = threading.Lock()
        self._new = threading.Condition(self._lock)
        self._frame: bytes | None = None
        self.seq = 0             # bumps on every new frame
        self.error: str | None = None
        self._stream = None
        self._out = None
        self.on_audio = on_audio

    # ---- lifecycle ----
    def start(self, timeout: float = 5.0) -> None:
        content = _content(timeout)
        if content is None or not content.displays():
            raise CaptureError("no display to capture")
        main = Q.CGMainDisplayID()
        display = next((d for d in content.displays() if d.displayID() == main), content.displays()[0])
        self._display = display
        filt, self._apps = _filter(content, display)
        try:
            scale = float(SC.SCShareableContent.infoForFilter_(filt).pointPixelScale())  # macOS 14+
        except AttributeError:
            scale = 2.0 if Q.CGDisplayPixelsWide(main) < display.width() * 2 else 1.0
        self.points = (int(display.width()), int(display.height()))
        px_w, px_h = int(display.width() * scale), int(display.height() * scale)
        f = min(1.0, self.max_width / px_w)
        self.w, self.h = int(px_w * f) & ~1, int(px_h * f) & ~1

        cfg = SC.SCStreamConfiguration.alloc().init()
        cfg.setWidth_(self.w)
        cfg.setHeight_(self.h)
        cfg.setPixelFormat_(Q.kCVPixelFormatType_32BGRA)
        cfg.setMinimumFrameInterval_(CM.CMTimeMake(1, self.max_fps))
        cfg.setShowsCursor_(True)
        cfg.setQueueDepth_(4)
        if self.on_audio is not None:
            cfg.setCapturesAudio_(True)
            cfg.setSampleRate_(AUDIO_RATE)
            cfg.setChannelCount_(AUDIO_CHANNELS)
            cfg.setExcludesCurrentProcessAudio_(True)  # Lapwing's own sounds stay out

        self._out = _Output.alloc().initWithOwner_(self)
        self._stream = SC.SCStream.alloc().initWithFilter_configuration_delegate_(filt, cfg, self._out)
        queue = dispatch.dispatch_queue_create(b"lapwing.screen", None)
        ok, err = self._stream.addStreamOutput_type_sampleHandlerQueue_error_(
            self._out, SC.SCStreamOutputTypeScreen, queue, None)
        if not ok:
            raise CaptureError(f"can't add stream output ({err})")
        audio_queue = None
        if self.on_audio is not None:
            audio_queue = dispatch.dispatch_queue_create(b"lapwing.audio", None)
            ok, err = self._stream.addStreamOutput_type_sampleHandlerQueue_error_(
                self._out, SC.SCStreamOutputTypeAudio, audio_queue, None)
            if not ok:
                log.warning("screen capture: no computer sound (%s)", err)
                self.on_audio = None
        # Keep every object the stream uses alive for as long as it runs: with a delegate set, letting these
        # go (even though SCStream should retain them) leaves the stream running but delivering no frames.
        self._keep = (content, display, filt, cfg, queue, audio_queue)
        self._stream.startCaptureWithCompletionHandler_(self._started)
        # The completion handler isn't always called without a main run loop; the first frame is the real signal.
        if self.next_frame(0, timeout) is None:
            self.stop()
            raise CaptureError(self.error or f"no frame in {timeout:.0f} s (is Screen Recording allowed?)")
        log.info("screen capture: ScreenCaptureKit %dx%d (display %dx%d pt, scale %.0f)",
                 self.w, self.h, *self.points, scale)
        threading.Thread(target=self._follow_apps, name="sck-apps", daemon=True).start()

    def _follow_apps(self) -> None:
        """The filter names the apps it shows, so an app opened after the start needs a new filter: check every
        2 s and update the running stream when the set of apps changed."""
        while self._stream is not None:
            time.sleep(APPS_EVERY_S)
            stream = self._stream
            content = _content(5)
            if stream is None or content is None:
                continue
            try:
                filt, apps = _filter(content, self._display)
                if apps != self._apps:
                    self._apps = apps
                    self._keep_filter = filt  # alive while the stream uses it
                    stream.updateContentFilter_completionHandler_(filt, None)
            except Exception as e:
                log.debug("screen capture: app list (%s)", e)

    def _started(self, err) -> None:
        if err is not None:
            self._on_stop(err)

    def stop(self) -> None:
        stream, self._stream = self._stream, None
        if stream is not None:
            try:
                stream.stopCaptureWithCompletionHandler_(self._stopped)
            except Exception as e:  # already stopped
                log.debug("screen capture: stop (%s)", e)

    def _stopped(self, _err) -> None:
        pass

    # ---- frames ----
    def _on_frame(self, sbuf) -> None:
        att = CM.CMSampleBufferGetSampleAttachmentsArray(sbuf, False)
        if not att or att[0].get(SC.SCStreamFrameInfoStatus) != SC.SCFrameStatusComplete:
            return  # idle / blank / suspended: nothing changed on screen
        pb = CM.CMSampleBufferGetImageBuffer(sbuf)
        if pb is None:
            return
        Q.CVPixelBufferLockBaseAddress(pb, Q.kCVPixelBufferLock_ReadOnly)
        try:
            bpr, h, w = Q.CVPixelBufferGetBytesPerRow(pb), Q.CVPixelBufferGetHeight(pb), Q.CVPixelBufferGetWidth(pb)
            raw = Q.CVPixelBufferGetBaseAddress(pb).as_buffer(bpr * h)
            if bpr == w * 4:
                data = bytes(raw)
            else:  # rows are padded: drop the padding
                import numpy as np

                data = np.frombuffer(raw, np.uint8).reshape(h, bpr)[:, :w * 4].tobytes()
        finally:
            Q.CVPixelBufferUnlockBaseAddress(pb, Q.kCVPixelBufferLock_ReadOnly)
        if (w, h) != (self.w, self.h):
            return  # display is changing size; the publisher restarts on its own
        with self._new:
            self._frame = data
            self.seq += 1
            self._new.notify_all()

    def _on_audio(self, sbuf) -> None:
        """Float PCM from ScreenCaptureKit (one plane per channel) → interleaved 16-bit for LiveKit."""
        cb = self.on_audio
        if cb is None:
            return
        try:
            n = int(CM.CMSampleBufferGetNumSamples(sbuf))
            asbd = CM.CMAudioFormatDescriptionGetStreamBasicDescription(CM.CMSampleBufferGetFormatDescription(sbuf))
            flags, channels = int(asbd[2]), int(asbd[6])  # mFormatFlags, mChannelsPerFrame
            block = CM.CMSampleBufferGetDataBuffer(sbuf)
            r = CM.CMBlockBufferCopyDataBytes(block, 0, CM.CMBlockBufferGetDataLength(block), None)
            data = r[1] if isinstance(r, tuple) else r
            if n <= 0 or not data or not (flags & 1):  # kAudioFormatFlagIsFloat
                return
            import numpy as np

            a = np.frombuffer(bytes(data), np.float32)
            if a.size != n * channels:
                return
            a = a.reshape(channels, n).T if flags & 32 else a.reshape(n, channels)  # kAudioFormatFlagIsNonInterleaved
            if channels == 1:
                a = np.repeat(a, 2, axis=1)
            cb((np.clip(a[:, :2], -1, 1) * 32767).astype(np.int16).tobytes(), n)
        except Exception as e:  # a bad buffer must never take the screen down
            log.debug("screen capture: audio buffer skipped (%s)", e)

    def _on_stop(self, error) -> None:
        with self._new:
            self.error = str(error) if error is not None else "capture stopped"
            self._new.notify_all()
        log.warning("screen capture: ScreenCaptureKit stopped (%s)", self.error)

    def latest(self) -> tuple[int, bytes | None]:
        with self._lock:
            return self.seq, self._frame

    def next_frame(self, after_seq: int, timeout: float) -> tuple[int, bytes] | None:
        """Wait up to `timeout` for a frame newer than `after_seq`; None on timeout or if capture stopped."""
        with self._new:
            self._new.wait_for(lambda: self.seq > after_seq or self.error is not None, timeout)
            if self.seq > after_seq and self._frame is not None:
                return self.seq, self._frame
            return None
