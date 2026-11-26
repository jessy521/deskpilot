"""The longer agent loop: compaction, file editing/search, web parsing, plan and memory tools."""
import pytest

from deskpilot_agent import config
from deskpilot_agent.agent import loop
from deskpilot_agent.agent.loop import SUMMARY_TAG, Agent
from deskpilot_agent.approvals import ApprovalBroker
from deskpilot_agent.config import Settings
from deskpilot_agent.tools import default_registry
from deskpilot_agent.tools.files import EditFile, ReadFile
from deskpilot_agent.tools.meta import Memory, UpdatePlan
from deskpilot_agent.tools.search import FindFiles, SearchFiles
from deskpilot_agent.tools.web import WebFetch, html_to_text, parse_ddg, parse_ddg_lite


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "HOME", tmp_path / ".deskpilot")
    return tmp_path


def make_agent(**kw):
    async def send(*a, **k):
        pass

    s = Settings(allowed_roots=["/"], **kw)
    return Agent(s, router=None, tools=default_registry(s), send=send, approvals=ApprovalBroker(send, timeout_s=5))


def long_history(n_pairs: int, out_size: int) -> list[dict]:
    msgs = [{"role": "system", "content": "sys"}, {"role": "user", "content": "do the thing"}]
    for i in range(n_pairs):
        call = {"id": f"c{i}", "type": "function", "function": {"name": "read_file", "arguments": "{}"}}
        msgs.append({"role": "assistant", "content": None, "tool_calls": [call]})
        msgs.append({"role": "tool", "tool_call_id": f"c{i}", "content": "x" * out_size})
    return msgs


async def test_compaction_shortens_old_tool_outputs_first():
    agent = make_agent(context_budget_chars=25_000)
    agent.history = long_history(10, 3000)  # ~31k chars; ~22k once the 4 oldest outputs are shortened
    await agent._fit_context()
    tools = [m for m in agent.history if m["role"] == "tool"]
    assert len(tools) == 10  # nothing dropped
    assert all(len(m["content"]) < 700 for m in tools[:-6]) and len(tools[-1]["content"]) == 3000


async def test_compaction_summarizes_and_keeps_tool_pairs(monkeypatch):
    seen = {}

    async def fake_summary(router, transcript):
        seen["t"] = transcript
        return "User wants the thing. Read 5 files."

    monkeypatch.setattr(loop, "summarize", fake_summary)
    agent = make_agent(context_budget_chars=5_000)
    agent.history = long_history(20, 3000)
    await agent._fit_context()
    h = agent.history
    assert h[0]["role"] == "system" and h[1]["content"].startswith(SUMMARY_TAG)
    assert "do the thing" in seen["t"]
    assert h[2]["role"] != "tool"
    ids = {c["id"] for m in h if m.get("tool_calls") for c in m["tool_calls"]}
    assert {m["tool_call_id"] for m in h if m["role"] == "tool"} == ids


async def test_compaction_falls_back_to_trimming_when_summary_fails():
    agent = make_agent(context_budget_chars=5_000)  # router=None: summarize raises
    agent.history = long_history(20, 3000)
    await agent._fit_context()
    assert len(agent.history) <= 13 and agent.history[1]["role"] != "tool"


async def test_edit_file(tmp_path):
    f = tmp_path / "a.txt"
    f.write_text("one\ntwo\ntwo\n")
    tool = EditFile(Settings(allowed_roots=[str(tmp_path)]))
    r = await tool.run(path=str(f), old_text="two", new_text="2")
    assert not r.ok and "2 times" in r.output
    r = await tool.run(path=str(f), old_text="one", new_text="1")
    assert r.ok and f.read_text() == "1\ntwo\ntwo\n"
    r = await tool.run(path=str(f), old_text="two", new_text="2", replace_all=True)
    assert r.ok and f.read_text() == "1\n2\n2\n"
    assert not (await tool.run(path=str(f), old_text="zzz", new_text="")).ok


async def test_read_file_slice(tmp_path):
    f = tmp_path / "a.txt"
    f.write_text("\n".join(f"line {i}" for i in range(1, 11)))
    r = await ReadFile(Settings(allowed_roots=[str(tmp_path)])).run(path=str(f), start_line=3, max_lines=2)
    assert "     3  line 3" in r.output and "line 5" not in r.output and "6 more lines" in r.output


async def test_find_and_search_files(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "Invoice-May.pdf").write_bytes(b"%PDF\0")
    (tmp_path / "docs" / "notes.md").write_text("hello\nbudget is 42\n")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "invoice.pdf").write_text("x")
    (tmp_path / ".secret").mkdir()
    (tmp_path / ".secret" / "notes.md").write_text("budget hidden")
    s = Settings(allowed_roots=[str(tmp_path)], blocked_paths=[])

    r = await FindFiles(s).run(pattern="invoice*", path=str(tmp_path))
    assert r.ok and r.output.strip() == str(tmp_path / "docs" / "Invoice-May.pdf")

    r = await SearchFiles(s).run(pattern=r"budget is \d+", path=str(tmp_path))
    assert r.output.strip() == f"{tmp_path / 'docs' / 'notes.md'}:2: budget is 42"

    assert not (await SearchFiles(s).run(pattern="(", path=str(tmp_path))).ok


async def test_search_skips_blocked_folders(tmp_path):
    (tmp_path / "keys").mkdir()
    (tmp_path / "keys" / "k.txt").write_text("token=abc")
    s = Settings(allowed_roots=[str(tmp_path)], blocked_paths=[str(tmp_path / "keys")])
    assert (await SearchFiles(s).run(pattern="token", path=str(tmp_path))).output == "no matches"


def test_parse_ddg():
    page = ('<a rel="nofollow" class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fdocs.python.org%2F3%2F'
            '&amp;rut=x">Python <b>docs</b></a> <a class="result__snippet" href="#">The <b>official</b> docs</a>')
    assert parse_ddg(page) == [("Python docs", "https://docs.python.org/3/", "The official docs")]


def test_parse_ddg_lite():
    page = ("<a rel=\"nofollow\" href=\"https://a.com/x?y=1&amp;z=2\" class='result-link'>A <b>site</b></a>"
            "<td class='result-snippet'>\n  About <b>A</b>\n</td>")
    assert parse_ddg_lite(page) == [("A site", "https://a.com/x?y=1&z=2", "About A")]


def test_html_to_text():
    title, text = html_to_text("<html><head><title>T</title><style>x{}</style></head>"
                               "<body><script>evil()</script><h1>Hi</h1><p>a &amp; b</p></body></html>")
    assert title == "T" and "evil" not in text and "Hi" in text and "a & b" in text


def test_web_fetch_asks_once_per_site():
    t = WebFetch(Settings())
    assert t.risk_for({"url": "https://a.com/x"}) == "medium"
    assert t.approval_scope({"url": "https://a.com/x"}) == t.approval_scope({"url": "https://a.com/y"}) == "web:a.com"


async def test_web_fetch_rejects_other_schemes():
    assert not (await WebFetch(Settings()).run(url="file:///etc/passwd")).ok


async def test_update_plan():
    r = await UpdatePlan(Settings()).run(steps=[{"step": "a", "status": "done"},
                                                {"step": "b", "status": "in_progress"},
                                                {"step": "c", "status": "pending"}])
    assert r.output == "[x] a\n[>] b\n[ ] c" and r.summary == "1/3 done: b"


async def test_memory_roundtrip_and_prompt(home):
    from deskpilot_agent.agent.prompts import system_prompt

    m = Memory(Settings())
    assert m.risk_for({"action": "add"}) == "medium" and m.risk_for({"action": "list"}) == "low"
    assert (await m.run(action="add", note="Prefers  Chrome\nover Safari")).ok
    assert (await m.run(action="list")).output == "1. Prefers Chrome over Safari"
    from deskpilot_agent.agent.prompts import task_context

    assert "1. Prefers Chrome over Safari" in task_context()
    assert "Prefers Chrome" not in system_prompt()  # the system prompt stays the same across tasks
    assert (await m.run(action="remove", number=1)).ok
    assert (await m.run(action="list")).output == "no notes yet"
    assert "memory notes" not in task_context()
