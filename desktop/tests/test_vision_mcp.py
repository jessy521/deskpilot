"""Seeing and clicking the screen by position, and tools from MCP servers."""
import sys
import time
from pathlib import Path

import numpy as np
import pytest

from deskpilot_agent.agent import llm
from deskpilot_agent.agent.loop import OLD_IMAGE, Agent
from deskpilot_agent.approvals import ApprovalBroker
from deskpilot_agent.config import MCPServerConfig, ProviderConfig, Settings
from deskpilot_agent.mcp_bridge import MCPManager, clean_schema, format_result, tool_name
from deskpilot_agent.tools import Registry, ToolResult, default_registry, vision
from deskpilot_agent.tools.vision import Look, ScreenClick, ScreenLook, ScreenScroll, draw_grid, to_point

DEMO = Path(__file__).parent / "fixtures" / "mcp_demo_server.py"


# ---------- vision ----------

def test_to_point_maps_0_1000_to_the_display():
    look = Look(left=-1440, top=0, width=1440, height=900, at=time.time())  # a display left of the main one
    assert to_point(look, 0, 0) == (-1440, 0)
    assert to_point(look, 1000, 1000) == (-1, 899)
    assert to_point(look, 500, 500) == (-720.5, 449.5)


def test_grid_is_faint_and_every_100():
    img = np.full((100, 200, 3), 255, dtype=np.uint8)
    draw_grid(img)
    assert tuple(img[5, 20]) == (255, 170, 255)  # column 20 = x 100
    assert tuple(img[5, 21]) == (255, 255, 255)


class FakeBackend:
    def __init__(self):
        self.events = []

    def trusted(self):
        return True

    def click(self, p, button, count):
        self.events.append(("click", p, button, count))

    def text(self, s):
        self.events.append(("text", s))

    def key(self, code, mods):
        self.events.append(("key", code))

    def move(self, p, dragging):
        self.events.append(("move", p))

    def scroll(self, dx, dy):
        self.events.append(("scroll", dx, dy))


@pytest.fixture
def screen(monkeypatch):
    fake = FakeBackend()
    monkeypatch.setattr("deskpilot_agent.stream.control.default_backend", lambda: fake)
    monkeypatch.setattr(vision, "LAST", Look(0, 0, 1440, 900, time.time()))
    monkeypatch.setattr(vision.asyncio, "sleep", _no_sleep)
    monkeypatch.setattr(vision, "cursor_pos", lambda: None)  # no wiggle unless a test asks for it
    return fake


async def _no_sleep(_s):
    pass


def fake_screen(monkeypatch, answers):
    """A 1000x500-point screen; ask_point answers from the list; captures are counted."""
    calls, grabs = [], []

    async def ask(settings, image, target):
        calls.append(target)
        return answers[len(calls) - 1]

    def grab(max_width=1600):
        grabs.append(max_width)
        return np.full((500, 1000, 3), 200, np.uint8), Look(0, 0, 1000, 500, time.time())

    monkeypatch.setattr(vision, "grab", grab)
    monkeypatch.setattr(vision, "ask_point", ask)
    monkeypatch.setattr(vision, "vision_available", lambda s: True)
    return calls, grabs


async def test_screen_click_finds_the_target_and_returns_a_screenshot(screen, monkeypatch):
    calls, grabs = fake_screen(monkeypatch, [(575, 500, "Play")])
    r = await ScreenClick(Settings()).run(target="Play button")
    assert r.ok and calls == ["Play button"]  # one pointing request
    x, y = screen.events[0][1]
    assert (round(x, 1), round(y, 1)) == (574.4, 249.5)  # .575 * (1000 - 1), .5 * (500 - 1)
    assert len(grabs) == 2  # one to find the target, one to show the result
    assert r.image is not None and r.image[:2] == b"\xff\xd8"  # JPEG for the model
    assert '"Play"' in r.output and "check" in r.output
    assert r.summary == 'click "Play"'


async def test_screen_click_target_not_found_hovers_and_looks_again(screen, monkeypatch):
    calls, _ = fake_screen(monkeypatch, [None, None])
    monkeypatch.setattr(vision, "_main_display", lambda: (0, 0, 1000, 500))
    r = await ScreenClick(Settings()).run(target="unicorn")
    assert not r.ok and "couldn't find" in r.output and "Don't guess" in r.output
    assert len(calls) == 2 and screen.events == [("move", (499.5, 224.55))]  # hovered, never clicked


async def test_hidden_control_found_after_hover(screen, monkeypatch):
    fake_screen(monkeypatch, [None, (900, 950, "Settings")])
    monkeypatch.setattr(vision, "_main_display", lambda: (0, 0, 1000, 500))
    r = await ScreenClick(Settings()).run(target="Settings gear")
    assert r.ok and [e[0] for e in screen.events] == ["move", "click"]


async def test_screen_click_types_and_submits(screen, monkeypatch):
    fake_screen(monkeypatch, [(500, 500, "Search")])
    r = await ScreenClick(Settings()).run(target="search box", type_text="hi", submit=True)
    assert r.ok
    assert [e[0] for e in screen.events] == ["click", "text", "key"] and screen.events[1] == ("text", "hi")


async def test_guessed_coordinates_are_ignored(screen, monkeypatch):
    calls, _ = fake_screen(monkeypatch, [(100, 100, "File")])
    r = await ScreenClick(Settings()).run(target="File menu", x=607, y=15)
    assert r.ok and calls == ["File menu"]  # found by pointing, not by the guess
    assert "x" not in ScreenClick.parameters["properties"]


def test_repeat_key_ignores_case_and_spacing():
    t = ScreenClick(Settings())
    assert t.repeat_key({"target": "Settings  icon", "x": 1}) == t.repeat_key({"target": "settings icon"})
    assert t.repeat_limit == 3


async def test_screen_scroll_returns_a_screenshot(screen, monkeypatch):
    fake_screen(monkeypatch, [(500, 500, "list")])
    r = await ScreenScroll(Settings()).run(direction="down", target="the song list")
    assert r.ok and r.image is not None


def test_data_url():
    assert vision.data_url(b"\xff\xd8abc").startswith("data:image/jpeg;base64,")
    assert vision.data_url(b"\x89PNGabc").startswith("data:image/png;base64,")


def test_parse_point():
    assert vision.parse_point('```json\n{"point": [250, 800]}\n```') == (800, 250, "")
    assert vision.parse_point('{"point": [250, 800], "label": "Subscribe"}') == (800, 250, "Subscribe")
    assert vision.parse_point('{"point": null}') is None
    assert vision.parse_point('{"point": [1200, 5]}') is None


def test_screen_click_risk():
    t = ScreenClick(Settings())
    assert t.risk_for({"target": "Play button"}) == "medium"
    assert t.approval_scope({"target": "Play button"}) == "screen"
    assert t.risk_for({"target": "Send button"}) == "high"
    assert t.approval_scope({"target": "Send button"}) is None


async def test_screen_look_without_a_vision_model(monkeypatch):
    s = Settings(providers=[ProviderConfig(name="groq", model="groq/x")])
    monkeypatch.setattr(llm, "get_secret", lambda _n: "key")
    r = await ScreenLook(s).run()
    assert not r.ok and "Gemini" in r.output


def test_vision_providers_need_a_key(monkeypatch):
    s = Settings(providers=[ProviderConfig(name="gemini", model="gemini/x", supports_vision=True),
                            ProviderConfig(name="ollama", model="ollama/llava", supports_vision=True, needs_key=False)])
    monkeypatch.setattr(llm, "get_secret", lambda _n: None)
    assert [p.name for p in llm.vision_providers(s)] == ["ollama"]


def test_image_history_goes_to_the_vision_group():
    img = {"role": "user", "content": [{"type": "text", "text": "x"},
                                       {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA"}}]}
    assert llm.has_image([{"role": "user", "content": "hi"}, img])
    assert not llm.has_image([{"role": "user", "content": "hi"}])


async def test_loop_attaches_screenshots_after_all_tool_results():
    sent = []

    async def send(t, p=None, session_id=None):
        sent.append(t)

    s = Settings()
    reg = default_registry(s)

    class Looker(ScreenLook):
        name = "look_fake"

        async def run(self):
            return ToolResult(True, "screenshot attached", "looked", image=b"\x89PNG-fake")

    reg.add(Looker(s))
    agent = Agent(s, router=None, tools=reg, send=send, approvals=ApprovalBroker(send, timeout_s=5))
    turns = iter(range(3))

    async def fake_turn(_sid):
        n = next(turns)
        if n < 2:  # two rounds, each: a look plus another call in the same message
            calls = [{"id": f"a{n}", "type": "function", "function": {"name": "look_fake", "arguments": "{}"}},
                     {"id": f"b{n}", "type": "function", "function": {"name": "update_plan",
                                                                      "arguments": '{"steps": []}'}}]
            return {"role": "assistant", "content": None, "tool_calls": calls}, "fake"
        return {"role": "assistant", "content": "done"}, "fake"

    agent._llm_turn = fake_turn
    agent.start("look twice", None)
    await agent._task
    roles = [m["role"] for m in agent.history[1:]]
    assert roles == ["user", "assistant", "tool", "tool", "user", "assistant", "tool", "tool", "user", "assistant"]
    images = [m for m in agent.history if isinstance(m.get("content"), list)]
    # both kept: clearing one on every step would break Claude's prompt cache each time
    assert len(images) == 2 and images[-1] is agent.history[-2]
    assert agent._size(agent.history) < len(agent.history[0]["content"]) + 10_000

    agent._drop_images(keep=0)  # what the next task does first
    assert not llm.has_image(agent.history)


# ---------- MCP ----------

def test_tool_name_is_provider_safe():
    assert tool_name("my notes", "list.items") == "my_notes__list_items"
    assert len(tool_name("s" * 40, "t" * 40)) == 64


def test_clean_schema():
    assert clean_schema(None) == {"type": "object", "properties": {}}
    assert clean_schema({"$schema": "x", "type": "object", "properties": {"a": {}}}) == {
        "type": "object", "properties": {"a": {}}}


def test_format_result():
    class Block:
        def __init__(self, **kw):
            self.__dict__.update(kw)

    r = Block(content=[Block(type="text", text="hello"), Block(type="image", data="..")], is_error=False,
              structured_content=None)
    assert format_result(r) == (True, "hello\n[image returned; not shown]")
    r = Block(content=[], is_error=True, structured_content={"n": 1})
    assert format_result(r) == (False, '{"n": 1}')


@pytest.fixture
async def demo():
    s = Settings(mcp_servers={"demo": MCPServerConfig(command=sys.executable, args=[str(DEMO)]),
                              "off": MCPServerConfig(command="nothing", enabled=False),
                              "bad": MCPServerConfig(command="/no/such/server")})
    reg = Registry([])
    m = MCPManager(s, reg)
    m.start()
    await m.wait_ready()
    yield m, reg
    await m.stop()


async def test_mcp_server_tools_join_the_registry(demo):
    m, reg = demo
    assert m.status["demo"] == "connected (3 tools)"
    assert m.status["bad"].startswith("failed")
    assert "off" not in m.status
    assert sorted(reg.names()) == ["demo__add", "demo__broken", "demo__save_note"]

    add = reg.get("demo__add")
    assert add.parameters["required"] == ["a", "b"] and add.description == "[demo] Add two numbers."
    assert add.risk_for({}) == "low"  # read-only
    assert (await add.run(a=2, b=3)).output == "5"

    save = reg.get("demo__save_note")
    assert save.risk_for({}) == "medium" and save.approval_scope({}) == "mcp:demo"

    r = await reg.get("demo__broken").run()
    assert not r.ok and "nope" in r.output

    await m.stop()
    assert reg.names() == []


def test_mcp_approve_setting():
    from deskpilot_agent.mcp_bridge import MCPTool

    class Spec:
        name, description, input_schema = "t", "d", {"type": "object"}
        annotations = None

    def risk(approve):
        return MCPTool(Settings(), "s", MCPServerConfig(command="x", approve=approve), Spec, None).risk_for({})

    assert (risk("once"), risk("always"), risk("never")) == ("medium", "high", "low")


def test_keychain_values(monkeypatch):
    from deskpilot_agent import mcp_bridge

    monkeypatch.setattr(mcp_bridge, "get_secret", lambda n: "s3cret" if n == "mcp:tok" else None)
    assert mcp_bridge.resolve_secret("keychain:tok") == "s3cret"
    assert mcp_bridge.resolve_secret("plain") == "plain"
    with pytest.raises(ValueError):
        mcp_bridge.resolve_secret("keychain:missing")


# ---------- live screen: switching away from a stalled capture ----------

async def test_stalled_capture_switches_to_screencapture(monkeypatch):
    from deskpilot_agent.stream import screen

    monkeypatch.setattr("deskpilot_agent.osinfo.IS_MAC", True)
    monkeypatch.setattr(screen, "_LEGACY_STALLED", False)
    g = screen._Grabber(1920)
    g.w, g.h = 4, 2
    old_ex = g._ex
    assert g.use_screencapture() is True
    assert g.fallback and g._ex is not old_ex and screen._LEGACY_STALLED
    assert g.use_screencapture() is False  # only once
    monkeypatch.setattr(g, "_grab_screencapture", lambda: b"frame")
    assert await g.frame() == b"frame"
    g.close()


async def test_no_switch_on_windows(monkeypatch):
    from deskpilot_agent.stream import screen

    monkeypatch.setattr("deskpilot_agent.osinfo.IS_MAC", False)
    g = screen._Grabber(1920)
    assert g.use_screencapture() is False and not g.fallback
    g.close()


async def test_loop_refuses_a_fourth_click_on_the_same_target():
    async def send(*a, **k):
        pass

    s = Settings()
    reg = default_registry(s)

    class FakeClick(ScreenClick):
        async def run(self, target, **_):
            return ToolResult(True, "clicked", "click")

    reg.add(FakeClick(s))
    agent = Agent(s, router=None, tools=reg, send=send, approvals=ApprovalBroker(send, timeout_s=5))
    agent._grants = {"screen"}  # approved for this task
    agent._repeats, agent._failures, agent._extras, agent._images = {}, {}, {}, []
    for i in range(4):
        call = {"id": f"c{i}", "type": "function",
                "function": {"name": "screen_click", "arguments": f'{{"target": "Settings icon", "x": {i}}}'}}
        await agent._handle_call(call, None)
    replies = [m["content"] for m in agent.history if m["role"] == "tool"]
    assert all("clicked" in r for r in replies[:3])
    assert "already did this 3 times" in replies[3]


async def test_pointer_wiggles_before_looking_for_a_target(screen, monkeypatch):
    fake_screen(monkeypatch, [(500, 500, "Play")])
    monkeypatch.setattr(vision, "cursor_pos", lambda: (100.0, 200.0))
    r = await ScreenClick(Settings()).run(target="Play")
    assert r.ok
    assert screen.events[:2] == [("move", (103.0, 203.0)), ("move", (100.0, 200.0))]  # wiggle, back in place
    assert screen.events[2][0] == "click"


def test_no_wiggle_without_input_permission():
    assert vision.nudge(None) is False


# ---------- messages sent while a task runs ----------

def make_agent_with(turns):
    sent = []

    async def send(t, p=None, session_id=None, **k):
        sent.append((t, p))

    s = Settings()
    agent = Agent(s, router=None, tools=default_registry(s), send=send, approvals=ApprovalBroker(send, timeout_s=5))
    seen = []
    it = iter(turns)

    async def fake_turn(_sid):
        seen.append([m for m in agent.history if m["role"] == "user"][-1]["content"])
        return next(it)(agent), "fake"

    agent._llm_turn = fake_turn
    return agent, sent, seen


async def test_message_sent_mid_task_reaches_the_next_step():
    plan = {"role": "assistant", "content": None, "tool_calls": [
        {"id": "c1", "type": "function", "function": {"name": "update_plan", "arguments": '{"steps": []}'}}]}

    def first(agent):
        agent.steer("actually use Chrome")  # arrives while the first step runs
        return plan

    agent, sent, seen = make_agent_with([first, lambda a: {"role": "assistant", "content": "ok, Chrome"}])
    agent.start("open youtube", None)
    await agent._task
    assert seen[0].startswith("open youtube\n\n<context>") and "actually use Chrome" in seen[1]
    assert ("chat.agent.done", {"text": "ok, Chrome", "model": "fake"}) in sent


async def test_message_sent_as_the_answer_finishes_is_not_lost():
    def answer(agent):
        agent.steer("and then pause it")  # arrives while the final answer is being written
        return {"role": "assistant", "content": "Opened it."}

    agent, sent, seen = make_agent_with([answer, lambda a: {"role": "assistant", "content": "Paused."}])
    agent.start("open youtube", None)
    await agent._task
    done = [p["text"] for t, p in sent if t == "chat.agent.done"]
    assert done == ["Opened it.", "Paused."] and "and then pause it" in seen[1]


async def test_stop_drops_unread_messages():
    agent, _, _ = make_agent_with([])
    agent.steer("x")
    agent.cancel()
    assert agent._inbox == []


# ---------- empty replies and replies that skip the work ----------

async def test_empty_reply_is_retried_instead_of_ending_silently():
    agent, sent, seen = make_agent_with([lambda a: {"role": "assistant", "content": None},
                                         lambda a: {"role": "assistant", "content": "Done: 0 1 1 2 3"}])
    agent.start("write fibonacci code and run it", None)
    await agent._task
    assert [p["text"] for t, p in sent if t == "chat.agent.done"] == ["Done: 0 1 1 2 3"]
    assert "came back empty" in seen[1]
    assert not any(m["role"] == "assistant" and not m.get("content") and not m.get("tool_calls")
                   for m in agent.history)  # the empty reply isn't kept


async def test_three_empty_replies_tell_the_user():
    empty = lambda a: {"role": "assistant", "content": ""}  # noqa: E731
    agent, sent, _ = make_agent_with([empty, empty, empty])
    agent.start("do it", None)
    await agent._task
    done = [p["text"] for t, p in sent if t == "chat.agent.done"]
    assert len(done) == 1 and "empty answer" in done[0]


async def test_code_shown_instead_of_run_gets_one_nudge():
    code = {"role": "assistant", "content": "Here it is:\n```python\ndef f():\n    return 1\n```"}
    agent, sent, seen = make_agent_with([lambda a: code, lambda a: code])
    agent.start("write a python program and run it", None)
    await agent._task
    assert "nothing ran" in seen[1] and "same place as before" in seen[1]
    assert len([t for t, _ in sent if t == "chat.agent.done"]) == 2  # nudged once, not forever


async def test_typed_out_tool_call_gets_a_nudge():
    typed = {"role": "assistant", "content": 'print(default_api.run_shell(command="ls"))'}
    agent, _, seen = make_agent_with([lambda a: typed, lambda a: {"role": "assistant", "content": "ok"}])
    agent.start("list my files", None)
    await agent._task
    assert "tool call as text" in seen[1]


async def test_plain_answers_are_not_nudged():
    agent, _, seen = make_agent_with([lambda a: {"role": "assistant", "content": "```\nx = 1\n```"}])
    agent.start("what does x = 1 mean in python?", None)
    await agent._task
    assert len(seen) == 1


# ---------- code is pasted, not typed ----------

class FakePasteboard:
    def __init__(self, before):
        self.value, self.history = before, []

    def stringForType_(self, _t):
        return self.value

    def clearContents(self):
        self.value = None

    def setString_forType_(self, s, _t):
        self.value = s
        self.history.append(s)
        return True


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS clipboard (AppKit); Windows pastes via win.paste_text")
def test_code_is_pasted_and_the_clipboard_put_back(monkeypatch):
    import AppKit

    from deskpilot_agent.tools import ui

    pb = FakePasteboard("user's clipboard")
    monkeypatch.setattr(AppKit, "NSPasteboard", type("FakeNS", (), {"generalPasteboard": staticmethod(lambda: pb)}))
    monkeypatch.setattr(ui.time, "sleep", lambda s: None)
    keys = FakeBackend()
    assert ui.paste_mac("package main\n\nfunc main() {\n}", keys)
    assert keys.events == [("key", 9)]  # cmd+V, no typed characters
    assert pb.history == ["package main\n\nfunc main() {\n}", "user's clipboard"]
    assert pb.value == "user's clipboard"


def test_short_text_is_typed_not_pasted():
    assert vision.paste_code("hello", FakeBackend()) is False


def test_ui_type_stops_after_the_same_text_three_times():
    from deskpilot_agent.tools.ui import UIType

    t = UIType(Settings())
    args = {"id": "e95", "text": "package main", "replace": True}
    assert t.repeat_limit == 3 and t.repeat_key(args) == t.repeat_key(dict(reversed(args.items())))


async def test_program_output_is_not_mistaken_for_unrun_code():
    # "run it" answered with the output in a code block: that's not code to run (this sent it to run_shell)
    out = {"role": "assistant", "content": "I ran it in the online compiler. Output:\n```\n[0, 1]\n```"}
    agent, _, seen = make_agent_with([lambda a: out])
    agent.start("run it", None)
    await agent._task
    assert len(seen) == 1


def _image_msg():
    return {"role": "user", "content": [{"type": "image_url", "image_url": {"url": "data:image/png;base64,AA"}}]}


def test_screenshots_are_cleared_in_one_batch():
    from deskpilot_agent.agent import loop

    agent, _, _ = make_agent_with([])
    for _ in range(loop.MAX_IMAGES):
        agent._images = [b"\x89PNG"]
        agent._attach_images()
    assert sum(isinstance(m.get("content"), list) for m in agent.history) == loop.MAX_IMAGES  # no edits yet
    agent._images = [b"\x89PNG"]
    agent._attach_images()  # one too many: trimmed once, to KEEP_IMAGES
    kept = [m for m in agent.history if isinstance(m.get("content"), list)]
    assert len(kept) == loop.KEEP_IMAGES
    assert sum(m.get("content") == OLD_IMAGE for m in agent.history) == loop.MAX_IMAGES + 1 - loop.KEEP_IMAGES


async def test_old_outputs_are_shortened_in_one_batch_with_room_to_spare():
    from deskpilot_agent.agent import loop

    agent, _, _ = make_agent_with([])
    agent.settings = agent.settings.model_copy(update={"context_budget_chars": 30_000})
    agent.history = [agent.history[0], {"role": "user", "content": "go"}]
    for i in range(12):  # ~37k chars: over the 30k budget
        agent.history.append({"role": "assistant", "content": None, "tool_calls": [
            {"id": f"c{i}", "type": "function", "function": {"name": "read_file", "arguments": "{}"}}]})
        agent.history.append({"role": "tool", "tool_call_id": f"c{i}", "content": "x" * 2500})
    await agent._fit_context()
    assert agent._size(agent.history) <= 30_000 * loop.TRIM_TO
    before = [m["content"] for m in agent.history]
    agent.history.append({"role": "assistant", "content": "next step"})
    await agent._fit_context()  # back under budget: the next steps are append-only (cache stays valid)
    assert [m["content"] for m in agent.history[:-1]] == before
