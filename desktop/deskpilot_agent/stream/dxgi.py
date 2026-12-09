"""Windows screen capture with DXGI Desktop Duplication: the fast path for the live screen.

Compared with mss (GDI BitBlt) it
  * copies the desktop on the GPU: ~2 ms per frame instead of ~45 ms (measured on the test VM),
  * only hands over a frame when something on screen changed (idle frames cost nothing).

Desktop Duplication leaves the mouse pointer out, so it's drawn into the frame here: the pointer image comes
from GetCursorInfo / DrawIconEx (rendered once on black and once on white to recover its transparency) and is
cached per cursor shape. The pointer is redrawn when it moves, even when the desktop itself didn't change.

Uses the `dxcam` package (only comtypes + numpy). The lock screen runs on a protected desktop that Desktop
Duplication can't see, so `locked()` tells the caller to switch to its lock-screen handling.
"""
from __future__ import annotations

import ctypes
import logging
import time

import numpy as np

log = logging.getLogger(__name__)

CURSOR_SHOWING = 0x1
DI_NORMAL = 0x3
LOCK_CHECK_S = 0.5  # how often to ask Windows whether the lock screen is up


class CaptureError(Exception):
    pass


def available() -> bool:
    try:
        import dxcam  # noqa: F401
    except Exception:  # not installed, or not Windows (it loads Windows-only libraries on import)
        return False
    return True


# ---- the mouse pointer ----
class _Point(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class _CursorInfo(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint32), ("flags", ctypes.c_uint32), ("hCursor", ctypes.c_void_p),
                ("ptScreenPos", _Point)]


class _IconInfo(ctypes.Structure):
    _fields_ = [("fIcon", ctypes.c_int), ("xHotspot", ctypes.c_uint32), ("yHotspot", ctypes.c_uint32),
                ("hbmMask", ctypes.c_void_p), ("hbmColor", ctypes.c_void_p)]


class _Bitmap(ctypes.Structure):
    _fields_ = [("bmType", ctypes.c_long), ("bmWidth", ctypes.c_long), ("bmHeight", ctypes.c_long),
                ("bmWidthBytes", ctypes.c_long), ("bmPlanes", ctypes.c_uint16), ("bmBitsPixel", ctypes.c_uint16),
                ("bmBits", ctypes.c_void_p)]


class _BitmapInfoHeader(ctypes.Structure):
    _fields_ = [("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_long), ("biHeight", ctypes.c_long),
                ("biPlanes", ctypes.c_uint16), ("biBitCount", ctypes.c_uint16), ("biCompression", ctypes.c_uint32),
                ("biSizeImage", ctypes.c_uint32), ("biXPelsPerMeter", ctypes.c_long),
                ("biYPelsPerMeter", ctypes.c_long), ("biClrUsed", ctypes.c_uint32), ("biClrImportant", ctypes.c_uint32)]


class _Pointer:
    """The current mouse pointer as a premultiplied BGR image + alpha, cached per cursor handle."""

    def __init__(self):
        from ctypes import wintypes as w

        u = ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined]
        g = ctypes.WinDLL("gdi32", use_last_error=True)  # type: ignore[attr-defined]
        u.GetCursorInfo.argtypes, u.GetCursorInfo.restype = [ctypes.POINTER(_CursorInfo)], w.BOOL
        u.GetIconInfo.argtypes, u.GetIconInfo.restype = [ctypes.c_void_p, ctypes.POINTER(_IconInfo)], w.BOOL
        u.DrawIconEx.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_int,
                                 ctypes.c_int, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint]
        u.DrawIconEx.restype = w.BOOL
        g.CreateCompatibleDC.argtypes, g.CreateCompatibleDC.restype = [ctypes.c_void_p], ctypes.c_void_p
        g.CreateDIBSection.argtypes = [ctypes.c_void_p, ctypes.POINTER(_BitmapInfoHeader), ctypes.c_uint,
                                       ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p, ctypes.c_uint32]
        g.CreateDIBSection.restype = ctypes.c_void_p
        g.SelectObject.argtypes, g.SelectObject.restype = [ctypes.c_void_p, ctypes.c_void_p], ctypes.c_void_p
        g.DeleteObject.argtypes, g.DeleteObject.restype = [ctypes.c_void_p], w.BOOL
        g.DeleteDC.argtypes, g.DeleteDC.restype = [ctypes.c_void_p], w.BOOL
        g.GetObjectW.argtypes, g.GetObjectW.restype = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p], ctypes.c_int
        self.u, self.g = u, g
        self._cache: dict[int, tuple[np.ndarray, np.ndarray, int, int]] = {}

    def state(self) -> tuple[int, int, int] | None:
        """(cursor handle, x, y) in screen pixels, or None while the pointer is hidden."""
        ci = _CursorInfo(cbSize=ctypes.sizeof(_CursorInfo))
        if not self.u.GetCursorInfo(ctypes.byref(ci)) or not (ci.flags & CURSOR_SHOWING) or not ci.hCursor:
            return None
        return ci.hCursor, ci.ptScreenPos.x, ci.ptScreenPos.y

    def image(self, handle: int) -> tuple[np.ndarray, np.ndarray, int, int] | None:
        """(premultiplied BGR (h, w, 3) uint16, alpha (h, w, 1) uint16, hotspot x, hotspot y), cached per handle."""
        if handle not in self._cache:
            img = self._render(handle)
            if img is None:
                return None
            if len(self._cache) > 32:
                self._cache.clear()
            self._cache[handle] = img
        return self._cache[handle]

    def _render(self, handle: int):
        info = _IconInfo()
        if not self.u.GetIconInfo(handle, ctypes.byref(info)):
            return None
        try:
            bm = _Bitmap()
            self.g.GetObjectW(info.hbmColor or info.hbmMask, ctypes.sizeof(_Bitmap), ctypes.byref(bm))
            w = bm.bmWidth
            h = bm.bmHeight if info.hbmColor else bm.bmHeight // 2  # monochrome: AND mask on top of XOR mask
            if w <= 0 or h <= 0 or w > 256 or h > 256:
                return None
            on_black, on_white = self._draw(handle, w, h, 0x00), self._draw(handle, w, h, 0xFF)
        finally:
            for hbm in (info.hbmMask, info.hbmColor):
                if hbm:
                    self.g.DeleteObject(hbm)
        if on_black is None or on_white is None:
            return None
        # A pixel with opacity a and colour c shows as a*c on black and a*c + (1-a)*255 on white.
        diff = on_white[..., :3].astype(np.int16) - on_black[..., :3].astype(np.int16)
        alpha = np.clip(255 - diff.max(axis=2, keepdims=True), 0, 255).astype(np.uint16)
        # Inverting pointers (the text I-beam) show white on black and black on white; drawing them
        # white keeps them visible on most backgrounds.
        return on_black[..., :3].astype(np.uint16), alpha, int(info.xHotspot), int(info.yHotspot)

    def _draw(self, handle: int, w: int, h: int, fill: int) -> np.ndarray | None:
        hdr = _BitmapInfoHeader(biSize=ctypes.sizeof(_BitmapInfoHeader), biWidth=w, biHeight=-h,  # top-down
                                biPlanes=1, biBitCount=32, biCompression=0)
        bits = ctypes.c_void_p()
        dc = self.g.CreateCompatibleDC(None)
        if not dc:
            return None
        dib = self.g.CreateDIBSection(dc, ctypes.byref(hdr), 0, ctypes.byref(bits), None, 0)
        try:
            if not dib or not bits.value:
                return None
            old = self.g.SelectObject(dc, dib)
            ctypes.memset(bits, fill, w * h * 4)
            ok = self.u.DrawIconEx(dc, 0, 0, handle, w, h, 0, None, DI_NORMAL)
            self.g.SelectObject(dc, old)
            if not ok:
                return None
            return np.ctypeslib.as_array((ctypes.c_uint8 * (w * h * 4)).from_address(bits.value)) \
                .reshape(h, w, 4).copy()
        finally:
            if dib:
                self.g.DeleteObject(dib)
            self.g.DeleteDC(dc)


def draw_pointer(frame: np.ndarray, img: np.ndarray, alpha: np.ndarray, x: int, y: int) -> None:
    """Blend a premultiplied pointer image into a BGRA frame in place, with its top-left at (x, y)."""
    fh, fw = frame.shape[:2]
    ph, pw = alpha.shape[:2]
    x0, y0, x1, y1 = max(x, 0), max(y, 0), min(x + pw, fw), min(y + ph, fh)
    if x0 >= x1 or y0 >= y1:
        return
    src = img[y0 - y:y1 - y, x0 - x:x1 - x]
    a = alpha[y0 - y:y1 - y, x0 - x:x1 - x]
    dst = frame[y0:y1, x0:x1, :3]
    dst[...] = ((dst.astype(np.uint16) * (255 - a) + 127) // 255 + src).clip(0, 255).astype(np.uint8)


def no_self_recovery(cam) -> None:
    """Make a dxcam camera report lost access instead of recovering by itself.

    dxcam 0.3 recovers from access loss (lock screen, UAC prompt, display mode change) inside grab() with a
    `while True` retry loop that only returns once the desktop is readable again. On the lock screen that
    blocks the capture thread until someone unlocks at the PC, so the phone gets no frames, not even the lock
    screen from the unlock helper (it's read on the same thread). Raising instead lets the caller fall back
    (older capture, lock-screen view) and restart Desktop Duplication itself once the desktop is back."""
    if hasattr(cam, "_recover_output"):
        def access_lost() -> None:
            raise CaptureError("Desktop Duplication lost access (lock screen or display change)")
        cam._recover_output = access_lost


def _scale_nearest(a: np.ndarray, s: float) -> np.ndarray:
    h, w = a.shape[:2]
    nh, nw = max(1, round(h * s)), max(1, round(w * s))
    return a[(np.arange(nh) * h // nh)][:, (np.arange(nw) * w // nw)]


class DesktopCapture:
    """The primary display via Desktop Duplication, scaled to `max_width`, with the pointer drawn in.

    `left, top, width, height`: the display's place on the virtual screen (from mss), used to put the pointer
    in the right spot and to check that Desktop Duplication captures the same display."""

    def __init__(self, max_width: int, left: int, top: int, width: int, height: int):
        self.max_width = max_width
        self.left, self.top, self.pw, self.ph = left, top, width, height
        s = min(1.0, max_width / width)
        self.scale = s
        self.w, self.h = int(width * s) & ~1, int(height * s) & ~1
        self.cam = None
        self.pointer: _Pointer | None = None
        self._clean: np.ndarray | None = None  # latest desktop frame at stream size, without the pointer
        self._pointer_key = None
        self._out: bytearray | None = None
        # Two output buffers used in turn: allocating 4-8 MB per frame costs more than copying into it, and
        # LiveKit copies each frame when it's handed over, so the one before last is always free to reuse.
        self._bufs: list[bytearray] = []
        self._next_buf = 0
        self._locked, self._lock_checked = False, 0.0

    def start(self, timeout: float = 2.0) -> None:
        import dxcam

        try:
            self.cam = dxcam.create(output_color="BGRA", max_buffer_len=2)
        except Exception as e:
            raise CaptureError(f"Desktop Duplication unavailable ({e})") from e
        no_self_recovery(self.cam)
        deadline = time.monotonic() + timeout
        try:
            while self._clean is None:
                if not self._next_desktop():
                    if time.monotonic() > deadline:
                        raise CaptureError("Desktop Duplication gave no frame")
                    time.sleep(0.02)
        except CaptureError:
            self.close()
            raise
        except Exception as e:
            self.close()
            raise CaptureError(str(e)) from e
        try:
            self.pointer = _Pointer()
        except (AttributeError, OSError) as e:
            log.warning("screen capture: can't read the mouse pointer (%s); streaming without it", e)
        log.info("screen capture: Desktop Duplication %dx%d (display %dx%d)", self.w, self.h, self.pw, self.ph)

    def close(self) -> None:
        cam, self.cam = self.cam, None
        if cam is not None:
            try:
                cam.release()
            except Exception as e:  # already gone (display change, lock screen)
                log.debug("screen capture: release (%s)", e)

    def locked(self) -> bool:
        """The lock screen (or a UAC prompt) is up: Desktop Duplication can't see it. Checked twice a second."""
        now = time.monotonic()
        if now - self._lock_checked >= LOCK_CHECK_S:
            from .. import win

            self._locked, self._lock_checked = bool(win.is_locked()), now
        return self._locked

    def _next_desktop(self) -> bool:
        """Take a new desktop frame if there is one. False when nothing changed."""
        frame = self.cam.grab()
        if frame is None:
            return False
        if frame.shape[:2] != (self.ph, self.pw):
            raise CaptureError(f"captured {frame.shape[1]}x{frame.shape[0]}, expected {self.pw}x{self.ph}")
        if self.scale < 1:
            from PIL import Image

            im = Image.frombuffer("RGBA", (self.pw, self.ph), np.ascontiguousarray(frame), "raw", "RGBA", 0, 1)
            frame = np.asarray(im.resize((self.w, self.h), Image.Resampling.BILINEAR, reducing_gap=2.0))
        else:
            frame = frame[:self.h, :self.w]  # a view: copied once, in grab()
        self._clean = frame
        return True

    def grab(self) -> bytearray:
        """The newest frame as BGRA bytes. Returns the same object while neither the desktop nor the pointer
        changed, so the publisher's change check is an identity check. Each new frame costs one copy: the
        desktop goes straight into the buffer that's sent, and the pointer is drawn there."""
        try:
            changed = self._next_desktop()
        except CaptureError:
            raise
        except Exception as e:  # access lost (display mode change, desktop switch): caller falls back
            raise CaptureError(str(e)) from e
        ptr = self.pointer.state() if self.pointer else None
        if not changed and ptr == self._pointer_key and self._out is not None:
            return self._out
        self._pointer_key = ptr
        if not self._bufs:
            self._bufs = [bytearray(self.w * self.h * 4) for _ in range(2)]
        out = self._bufs[self._next_buf]  # never the one returned last time: that's the publisher's `last`
        self._next_buf ^= 1
        frame = np.frombuffer(out, np.uint8).reshape(self.h, self.w, 4)
        frame[...] = self._clean
        if ptr is not None and (img := self.pointer.image(ptr[0])) is not None:
            color, alpha, hx, hy = img
            if self.scale < 1:
                color, alpha = _scale_nearest(color, self.scale), _scale_nearest(alpha, self.scale)
            x = round((ptr[1] - self.left - hx) * self.scale)
            y = round((ptr[2] - self.top - hy) * self.scale)
            draw_pointer(frame, color, alpha, x, y)
        self._out = out
        return out
