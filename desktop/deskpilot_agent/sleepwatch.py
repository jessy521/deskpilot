"""Waking a sleeping computer from the phone.

While a Mac sleeps it keeps doing short "dark wakes" (screen off, about 45 s, every minute or two at first),
and the agent reconnects to the backend during each one. So:

- The menu-bar app signals the agent when the Mac is about to sleep (SIGUSR1) and when it is fully awake again
  (SIGUSR2); dark wakes send no signal, so the agent stays "asleep" through them and says so whenever it
  connects. Phones then show "Asleep" and a Wake button instead of "Offline".
- A phone's Wake request waits on the backend and arrives at the next check-in; `wake` then declares user
  activity, which turns the dark wake into a full wake (it never unlocks anything).
- A clock jump (wall time moved far more than monotonic time) means the computer just slept: the old socket is
  dead, so reconnect at once instead of spending the short dark wake waiting for it to time out.
"""
from __future__ import annotations

import asyncio
import logging
import signal
import time

from .connection.ws_client import ControlChannel
from .osinfo import IS_WINDOWS

log = logging.getLogger(__name__)

SETTLE_S = 2.0  # after declaring user activity, how long until the display is on
JUMP_S = 5.0  # wall clock ahead of the monotonic clock by this much since the last tick = we were asleep


class SleepWatch:
    def __init__(self, channel: ControlChannel):
        self.channel = channel
        self._tasks: set[asyncio.Task] = set()

    def install(self, loop: asyncio.AbstractEventLoop) -> None:
        """Listen for the menu-bar app's sleep/wake signals (macOS) and start the clock-jump watch."""
        if not IS_WINDOWS:
            loop.add_signal_handler(signal.SIGUSR1, lambda: self._spawn(self.going_to_sleep()))
            loop.add_signal_handler(signal.SIGUSR2, lambda: self._spawn(self.woke_fully()))
            # the menu-bar app only signals after this line: unhandled, the signals would end the agent
            log.info("sleep signals ready")
        self._spawn(self.watch_clock())

    def _spawn(self, coro) -> None:
        t = asyncio.ensure_future(coro)
        self._tasks.add(t)
        t.add_done_callback(self._tasks.discard)

    async def going_to_sleep(self) -> None:
        log.info("computer is going to sleep; phones will see it as asleep")
        await self.channel.set_asleep(True)

    async def woke_fully(self) -> None:
        if self.channel.asleep:
            log.info("computer is awake again")
        await self.channel.set_asleep(False)

    async def wake(self) -> None:
        """A phone asked to wake the computer (from the backend, content-free)."""
        from .tools import system

        log.info("wake requested from the phone")
        await asyncio.to_thread(system.wake_display)
        await asyncio.sleep(SETTLE_S)
        # normally the menu-bar app's SIGUSR2 says this too; the display coming on settles it if it didn't
        if not await asyncio.to_thread(system.display_asleep):
            await self.woke_fully()

    async def watch_clock(self, tick: float = 1.0, clocks=(time.time, time.monotonic)) -> None:
        wall, mono = clocks
        offset = wall() - mono()
        while True:
            await asyncio.sleep(tick)
            now = wall() - mono()
            if now - offset > JUMP_S:
                log.info("woke after about %.0f s asleep; reconnecting now", now - offset)
                self.channel.reconnect_now()
            offset = now
