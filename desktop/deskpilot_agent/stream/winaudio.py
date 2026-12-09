"""Windows: capture what the speakers play (WASAPI loopback), for the live screen's sound.

Uses the `soundcard` package (numpy + cffi). Runs on its own thread and hands 20 ms blocks of 48 kHz stereo
16-bit PCM to a callback, like stream/sck.py does on the Mac.
"""
from __future__ import annotations

import logging
import threading
from collections.abc import Callable

log = logging.getLogger(__name__)

RATE, CHANNELS, BLOCK = 48000, 2, 960  # 20 ms


def available() -> bool:
    try:
        import soundcard  # noqa: F401
    except Exception:  # not installed, or no audio system
        return False
    return True


class Loopback:
    def __init__(self, on_audio: Callable[[bytes, int], None]):
        self.on_audio = on_audio
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self.error: str | None = None

    def start(self, timeout: float = 3.0) -> None:
        self._thread = threading.Thread(target=self._run, name="screen-audio", daemon=True)
        self._thread.start()
        if not self._ready.wait(timeout) or self.error:
            self.stop()
            raise RuntimeError(self.error or "the speakers didn't start")

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        import ctypes

        com = False
        try:
            import numpy as np
            import soundcard as sc  # first: its COM setup fails if COM is already on (S_FALSE = error)

            # COM must be on in every thread that uses audio devices, and soundcard only starts it in the thread that
            # imported it; without this: "Error 0x800401f0" (CO_E_NOTINITIALIZED).
            com = ctypes.windll.ole32.CoInitializeEx(None, 0) in (0, 1)  # COINIT_MULTITHREADED; S_OK / S_FALSE

            speaker = sc.default_speaker()
            mic = sc.get_microphone(id=str(speaker.name), include_loopback=True)
            with mic.recorder(samplerate=RATE, channels=CHANNELS, blocksize=BLOCK) as rec:
                log.info("screen capture: computer sound from %s", speaker.name)
                self._ready.set()
                while not self._stop.is_set():
                    a = rec.record(numframes=BLOCK)  # float32, (frames, channels); silence while nothing plays
                    if a.size:
                        self.on_audio((np.clip(a[:, :CHANNELS], -1, 1) * 32767).astype(np.int16).tobytes(), len(a))
        except Exception as e:
            self.error = str(e) or type(e).__name__
            log.warning("screen capture: computer sound stopped (%s)", self.error)
        finally:
            self._ready.set()
            if com:
                ctypes.windll.ole32.CoUninitialize()
