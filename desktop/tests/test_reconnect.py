"""Reconnects: the laptop's outbox while offline, and catching a phone up on what it missed."""
import json

from deskpilot_agent.approvals import ApprovalBroker
from deskpilot_agent.connection import journal as journal_mod
from deskpilot_agent.connection import ws_client
from deskpilot_agent.connection.journal import Journal


class Recorder:
    def __init__(self):
        self.sent: list[tuple[str, dict, str | None, list | None]] = []

    async def __call__(self, type_, payload=None, session_id=None, to=None):
        self.sent.append((type_, payload or {}, session_id, to))

    def types(self, to=None):
        return [t for t, _, _, dest in self.sent if dest == to]


# ---- outbox ----
class FakeWS:
    def __init__(self):
        self.out: list[str] = []

    async def send(self, data):
        self.out.append(data)


async def test_messages_sent_while_offline_go_out_in_order_after_reconnecting():
    ch = ws_client.ControlChannel("https://example.test", "tok", on_message=None)
    await ch.send("e2ee.msg", {"n": 1})
    await ch.send("pong", {})  # liveness answers aren't kept
    await ch.send("e2ee.msg", {"n": 2})
    ws = FakeWS()
    await ch._flush(ws)
    assert [json.loads(d)["payload"]["n"] for d in ws.out] == [1, 2]
    assert not ch._outbox


async def test_messages_too_old_for_the_phone_are_dropped(monkeypatch):
    ch = ws_client.ControlChannel("https://example.test", "tok", on_message=None)
    await ch.send("e2ee.msg", {"n": 1})
    t0 = ch._outbox[0][0]
    monkeypatch.setattr(ws_client.time, "monotonic", lambda: t0 + ws_client.OUTBOX_MAX_AGE_S + 1)
    ws = FakeWS()
    await ch._flush(ws)
    assert ws.out == [] and not ch._outbox


# ---- journal ----
async def test_only_messages_that_matter_are_numbered():
    rec = Recorder()
    j = Journal(rec)
    start = j.seq
    await j.send("chat.agent.delta", {"text": "Hel"}, "s")
    await j.send("chat.agent.done", {"text": "Hello"}, "s")
    await j.send("voice.text", {"text": "hi"}, "s", to=["p1"])  # a reply to one phone: not kept
    assert "seq" not in rec.sent[0][1] and rec.sent[1][1]["seq"] == start + 1
    assert "seq" not in rec.sent[2][1] and j.seq == start + 1


async def test_reconnected_phone_gets_what_it_missed_then_the_current_state():
    rec = Recorder()
    j = Journal(rec)
    await j.send("tool.call", {"call_id": "a"}, "s")
    seen = j.seq
    await j.send("tool.result", {"call_id": "a", "ok": True}, "s")
    await j.send("agent.status", {"state": "thinking"}, "s")
    await j.send("chat.agent.done", {"text": "Done"}, "s")
    rec.sent.clear()
    assert await j.sync(seen, "p1") == 2
    assert rec.types(["p1"]) == ["tool.result", "chat.agent.done", "agent.status", "session.synced"]
    assert rec.sent[2][1] == {"state": "thinking"}
    assert rec.sent[-1][1]["seq"] == j.seq


async def test_a_freshly_opened_app_gets_only_the_current_state():
    rec = Recorder()
    j = Journal(rec)
    await j.send("chat.agent.done", {"text": "old"}, "s")
    rec.sent.clear()
    assert await j.sync(None, "p1") == 0
    assert rec.types(["p1"]) == ["agent.status", "session.synced"]


async def test_numbers_keep_increasing_after_a_restart(monkeypatch):
    first = Journal(Recorder())
    await first.send("chat.agent.done", {"text": "x"})
    monkeypatch.setattr(journal_mod.time, "time", lambda: first.seq / 1000 + 1)  # restarted a second later
    assert Journal(Recorder()).seq > first.seq


async def test_waiting_approvals_are_sent_again_and_answered_ones_are_not():
    import asyncio

    rec = Recorder()
    broker = ApprovalBroker(rec, timeout_s=5)
    j = Journal(rec, broker.pending_requests)
    task = asyncio.create_task(broker.request("c1", "run_shell", {"cmd": "ls"}, "high", "list", "s"))
    await asyncio.sleep(0)
    rec.sent.clear()
    await j.sync(None, "p1")
    assert "approval.request" in rec.types(["p1"])
    broker.resolve({"call_id": "c1", "approved": True})
    assert await task is True
    rec.sent.clear()
    await j.sync(None, "p1")
    assert "approval.request" not in rec.types(["p1"])
