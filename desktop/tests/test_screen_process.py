"""The live screen runs in its own process: a crash there must not stop the agent, and viewers get it back."""
from __future__ import annotations

import asyncio
import json
import sys
import textwrap

import pytest

from deskpilot_agent.stream import process, worker

# A stand-in for stream/worker.py: speaks the same protocol, and crashes on "start" while the counter file
# says it still has crashes left (like a native crash in LiveKit or capture).
FAKE_WORKER = textwrap.dedent("""
    import json, os, sys
    counter = sys.argv[1]
    viewers, key = 0, None
    def emit(o):
        sys.stdout.write(json.dumps(o) + "\\n"); sys.stdout.flush()
    for line in sys.stdin:
        cmd = json.loads(line)["cmd"]
        if cmd == "start":
            left = int(open(counter).read())
            if left > 0:
                open(counter, "w").write(str(left - 1))
                os._exit(3)
            viewers += 1
            if key is None:
                key = os.urandom(4).hex()
                emit({"ev": "media_key", "key": key})
        elif cmd == "stop":
            viewers = max(0, viewers - 1)
            if viewers == 0:
                key = None
        emit({"ev": "state", "running": viewers > 0, "viewers": viewers, "media_key": key})
""")


@pytest.fixture
def fake(tmp_path, monkeypatch):
    monkeypatch.setattr(process, "RESTART_DELAY_S", 0.01)
    script = tmp_path / "fake_worker.py"
    script.write_text(FAKE_WORKER)
    counter = tmp_path / "crashes_left"

    def make(crashes: int):
        counter.write_text(str(crashes))
        keys: list[str] = []
        failed: list[str] = []
        sp = process.ScreenProcess(keys.append, failed.append, argv=[sys.executable, str(script), str(counter)])
        return sp, keys, failed
    return make


async def until(cond, timeout=10.0):
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while not cond():
        assert loop.time() < end, "timed out"
        await asyncio.sleep(0.02)


async def test_start_stop_mirrors_the_worker(fake):
    sp, keys, failed = fake(0)
    sp.start()
    await until(lambda: sp.running)
    assert sp.media_key == keys[0] and sp.viewers == 1
    sp.stop()
    await until(lambda: not sp.running)
    assert sp.media_key is None and sp.viewers == 0
    await sp.close()
    assert not failed


async def test_crash_while_watching_restarts_with_a_new_key(fake):
    sp, keys, failed = fake(1)  # the first start crashes the process
    sp.start()
    await until(lambda: sp.running)
    assert len(keys) == 1 and sp.viewers == 1
    assert not failed
    await sp.close()


async def test_gives_up_after_repeated_crashes_and_tells_the_phone(fake):
    sp, keys, failed = fake(process.MAX_CRASHES)
    sp.start()
    await until(lambda: failed)
    assert "crashing" in failed[0] and not sp.running and sp.viewers == 0 and not keys
    # opening the screen again tries again (the counter is used up now, so it works)
    sp.start()
    await until(lambda: sp.running)
    await sp.close()


async def test_stop_before_the_process_exists_is_harmless(fake):
    sp, _keys, failed = fake(0)
    sp.stop()
    sp.restart()
    await asyncio.sleep(0.1)
    assert sp._proc is None and not failed
    await sp.close()


def test_describe_exit_shows_windows_crash_codes():
    assert process.describe_exit(0xC0000005) == "exit code 3221225477 (0xC0000005)"
    assert process.describe_exit(-11) == "signal 11"
    assert process.describe_exit(3) == "exit code 3"


class FakePublisher:
    def __init__(self):
        self._viewers, self._task, self.media_key, self.calls = 0, None, None, []

    @property
    def running(self):
        return self._viewers > 0

    def start(self):
        self.calls.append("start")
        self._viewers += 1
        self.media_key = "k"

    def stop(self):
        self.calls.append("stop")
        self._viewers -= 1

    def restart(self):
        self.calls.append("restart")


async def test_worker_applies_commands_and_reports_state():
    pub, events = FakePublisher(), []
    lines = iter([json.dumps({"cmd": "start"}) + "\n", "not json\n", json.dumps({"cmd": "restart"}) + "\n",
                  json.dumps({"cmd": "stop"}) + "\n", ""])

    async def read_line():
        await asyncio.sleep(0)
        return next(lines)

    await worker.serve(pub, read_line, events.append)
    assert pub.calls == ["start", "restart", "stop"]
    states = [(e["running"], e["viewers"]) for e in events if e["ev"] == "state"]
    assert states[0] == (False, 0) and (True, 1) in states and states[-1] == (False, 0)
