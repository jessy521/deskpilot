from typing import ClassVar

import pytest

from deskpilot_agent.agent.loop import Agent
from deskpilot_agent.config import Settings
from deskpilot_agent.tools.base import Registry, Tool, ToolResult
from deskpilot_agent.tools.ui import SESSION, Item, UIKey, UIPress, _filter, walk


# ---- a fake Accessibility tree: dict nodes ----
def node(role, children=(), actions=(), **attrs):
    return {"AXRole": role, "AXChildren": list(children), "_actions": list(actions), **attrs}


WINDOW = node("AXWindow", [
    node("AXGroup", [
        node("AXButton", actions=["AXPress"], AXDescription="Play"),
        node("AXButton", actions=["AXPress"]),  # unlabeled icon button: skipped
        node("AXTextField", AXPlaceholderValue="What do you want to play?", AXValue=""),
        node("AXStaticText", AXValue="Arijit Singh"),
        node("AXGroup", [node("AXLink", actions=["AXPress"], AXTitle="Tum Hi Ho")]),
        node("AXButton", actions=["AXPress"], AXTitle="Delete playlist", AXEnabled=False),
    ]),
])


def attr(el, name):
    return el.get(name)


def actions(el):
    return el["_actions"]


def test_walk_collects_labeled_controls_and_text_in_reading_order():
    items = walk(WINDOW, attr, actions)
    got = [(i.role, i.label) for i in items]
    assert got == [
        ("AXButton", "Play"),
        ("AXTextField", "What do you want to play?"),
        ("AXStaticText", "Arijit Singh"),
        ("AXButton", "Delete playlist"),
        ("AXLink", "Tum Hi Ho"),
    ]
    assert items[3].enabled is False
    assert items[0].line("e1") == 'e1 button "Play"'
    assert items[3].line("e4") == 'e4 button "Delete playlist" (disabled)'


def test_query_filter_keeps_original_ids():
    items = walk(WINDOW, attr, actions)
    assert [k for k, _ in _filter(items, "play")] == ["e1", "e2", "e4"]
    assert [k for k, _ in _filter(items, "tum ho")] == ["e5"]


@pytest.fixture
def session():
    SESSION.app_name, SESSION.pid = "Spotify", 1
    SESSION.items = {"e1": Item(None, "AXButton", "Play"), "e2": Item(None, "AXButton", "Send message"),
                     "e3": Item(None, "AXButton", "Buy now"), "e4": Item(None, "AXRow", "Tum Hi Ho")}
    yield SESSION
    SESSION.app_name, SESSION.items = "", {}


def test_risky_buttons_always_ask_normal_ones_share_the_app_scope(session):
    t = UIPress(Settings())
    assert t.risk_for({"id": "e1"}) == "medium" and t.approval_scope({"id": "e1"}) == "app:spotify"
    for risky in ("e2", "e3"):
        assert t.risk_for({"id": risky}) == "high" and t.approval_scope({"id": risky}) is None
    assert "Spotify" in t.approval_reason({"id": "e1"})
    k = UIKey(Settings())
    assert k.risk_for({"key": "q", "mods": ["cmd"]}) == "high"
    assert k.risk_for({"key": "space"}) == "medium"


# ---- the loop asks once per app per task, but always for high risk ----
class FakeUI(Tool):
    name = "fake_ui"
    description = "x"
    parameters: ClassVar[dict] = {"type": "object", "properties": {"label": {"type": "string"}}}
    risk = "medium"

    def risk_for(self, args):
        return "high" if args.get("label") == "Send" else "medium"

    def approval_scope(self, args):
        return None if self.risk_for(args) == "high" else "ui:Spotify"

    async def run(self, label: str = "") -> ToolResult:
        return ToolResult(True, f"pressed {label}", "pressed")


class CountingApprovals:
    def __init__(self):
        self.asked = []

    async def request(self, call_id, name, args, risk, reason, session_id):
        self.asked.append(args["label"])
        return True

    def cancel_all(self):
        pass


async def test_one_approval_per_app_per_task_but_send_always_asks():
    sent = []

    async def send(t, p=None, s=None):
        sent.append((t, p))

    approvals = CountingApprovals()
    agent = Agent(Settings(), router=None, tools=Registry([FakeUI(Settings())]), send=send, approvals=approvals)
    script = [["Play", "Next"], ["Send"], []]

    async def fake_turn(_sid):
        labels = script.pop(0)
        calls = [{"id": f"c{i}{lab}", "type": "function",
                  "function": {"name": "fake_ui", "arguments": f'{{"label": "{lab}"}}'}}
                 for i, lab in enumerate(labels)]
        return ({"role": "assistant", "content": None if calls else "done", **({"tool_calls": calls} if calls else {})},
                "fake")

    agent._llm_turn = fake_turn
    agent.start("play something", None)
    await agent._task
    assert approvals.asked == ["Play", "Send"]  # "Next" rode on the Spotify grant; "Send" asked again

    # a new task starts with no grants
    script[:] = [["Play"], []]
    agent.start("again", None)
    await agent._task
    assert approvals.asked == ["Play", "Send", "Play"]


async def test_an_app_approval_lasts_for_the_chat_not_beyond():
    async def send(t, p=None, s=None):
        pass

    approvals = CountingApprovals()
    agent = Agent(Settings(), router=None, tools=Registry([FakeUI(Settings())]), send=send, approvals=approvals)
    script: list = []

    async def fake_turn(_sid):
        labels = script.pop(0)
        calls = [{"id": f"c{i}{lab}", "type": "function",
                  "function": {"name": "fake_ui", "arguments": f'{{"label": "{lab}"}}'}}
                 for i, lab in enumerate(labels)]
        return ({"role": "assistant", "content": None if calls else "done", **({"tool_calls": calls} if calls else {})},
                "fake")

    agent._llm_turn = fake_turn
    for sid, phone in (("chat-1", "phone-a"), ("chat-1", "phone-a"), ("chat-2", "phone-a"), ("chat-1", "phone-b")):
        script[:] = [["Play"], []]
        agent.start("play", sid, phone)
        await agent._task
    # the follow-up in chat-1 rode on its grant; a new chat, or another phone, asks again
    assert approvals.asked == ["Play", "Play", "Play"]


async def test_identical_failing_call_is_not_run_a_third_time():
    runs = []

    class Broken(Tool):
        name = "broken"
        description = "x"
        parameters: ClassVar[dict] = {"type": "object", "properties": {}}
        risk = "low"

        async def run(self, **kw) -> ToolResult:
            runs.append(1)
            return ToolResult(False, "unknown key 'brightness up'", "bad key")

    async def send(*a, **k):
        pass

    agent = Agent(Settings(), router=None, tools=Registry([Broken(Settings())]), send=send,
                  approvals=CountingApprovals())
    turns = [[{"id": f"c{i}", "type": "function", "function": {"name": "broken", "arguments": "{}"}}]
             for i in range(4)] + [[]]

    async def fake_turn(_sid):
        calls = turns.pop(0)
        msg = {"role": "assistant", "content": None if calls else "gave up"}
        if calls:
            msg["tool_calls"] = calls
        return msg, "fake"

    agent._llm_turn = fake_turn
    agent.start("brighter", None)
    await agent._task
    assert len(runs) == 2  # the 3rd and 4th identical attempts were refused without running
    assert "already failed twice" in agent.history[-2]["content"]
