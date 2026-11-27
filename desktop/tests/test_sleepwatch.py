"""Waking a sleeping computer: saying "asleep" to the backend, reconnecting fast, and waking on request."""
import asyncio
import json
import os
import signal
import sys

import pytest

from deskpilot_agent import sleepwatch
from deskpilot_agent.connection import ws_client


class FakeWS:
    def __init__(self):
        self.out: list[dict] = []
        self.aborted = False
        outer = self

        class Transport:
            def abort(self):
                outer.aborted = True

        self.transport = Transport()

    async def send(self, data):
        self.out.append(json.loads(data))


def channel(ws=None):
    ch = ws_client.ControlChannel("https://example.test", "tok", on_message=None)
    ch._ws = ws
    return ch


async def test_presence_goes_to_the_backend_when_connected():
    ws = FakeWS()
    w = sleepwatch.SleepWatch(channel(ws))
    await w.going_to_sleep()
    await w.woke_fully()
    assert [(m["type"], m["payload"]) for m in ws.out] == [
        ("presence", {"state": "asleep"}), ("presence", {"state": "awake"})]


async def test_presence_is_not_queued_while_disconnected():
    """It is sent fresh on every connection instead, so a stale "asleep" can never follow an "awake"."""
    ch = channel()
    await sleepwatch.SleepWatch(ch).going_to_sleep()
    assert ch.asleep and not ch._outbox


async def test_a_clock_jump_means_we_slept_and_reconnects_at_once():
    ws = FakeWS()
    ch = channel(ws)
    wall = [1000.0]
    clocks = (lambda: wall[0], lambda: 50.0)  # the monotonic clock pauses while asleep
    task = asyncio.ensure_future(sleepwatch.SleepWatch(ch).watch_clock(tick=0.01, clocks=clocks))
    await asyncio.sleep(0.05)
    assert not ws.aborted  # no jump, no reconnect
    wall[0] += 120  # two minutes asleep
    await asyncio.sleep(0.05)
    task.cancel()
    assert ws.aborted and ch._fast


@pytest.fixture
def no_wait(monkeypatch):
    monkeypatch.setattr(sleepwatch, "SETTLE_S", 0)


async def test_wake_turns_the_display_on_and_reports_awake(monkeypatch, no_wait):
    from deskpilot_agent.tools import system

    calls = []
    monkeypatch.setattr(system, "wake_display", lambda: calls.append("wake"))
    monkeypatch.setattr(system, "display_asleep", lambda: False)
    ws = FakeWS()
    ch = channel(ws)
    ch.asleep = True
    await sleepwatch.SleepWatch(ch).wake()
    assert calls == ["wake"] and not ch.asleep
    assert ws.out[-1]["payload"] == {"state": "awake"}


async def test_wake_that_did_not_take_keeps_saying_asleep(monkeypatch, no_wait):
    from deskpilot_agent.tools import system

    monkeypatch.setattr(system, "wake_display", lambda: None)
    monkeypatch.setattr(system, "display_asleep", lambda: True)
    ch = channel(FakeWS())
    ch.asleep = True
    await sleepwatch.SleepWatch(ch).wake()
    assert ch.asleep


@pytest.mark.skipif(sys.platform == "win32", reason="the macOS menu-bar app signals the agent")
async def test_menu_bar_app_signals_sleep_and_wake():
    ws = FakeWS()
    ch = channel(ws)
    w = sleepwatch.SleepWatch(ch)
    loop = asyncio.get_running_loop()
    w.install(loop)
    try:
        os.kill(os.getpid(), signal.SIGUSR1)
        await asyncio.sleep(0.05)
        assert ch.asleep
        os.kill(os.getpid(), signal.SIGUSR1)  # a second sleep notice works too (a new coroutine each time)
        await asyncio.sleep(0.05)
        os.kill(os.getpid(), signal.SIGUSR2)
        await asyncio.sleep(0.05)
        assert not ch.asleep
        assert [m["payload"]["state"] for m in ws.out] == ["asleep", "asleep", "awake"]
    finally:
        loop.remove_signal_handler(signal.SIGUSR1)
        loop.remove_signal_handler(signal.SIGUSR2)
        for t in list(w._tasks):
            t.cancel()
