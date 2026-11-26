"""Claude as the agent's model: per-provider settings, thinking blocks kept in history, the key command."""
import sys
from pathlib import Path

from deskpilot_agent.agent import llm
from deskpilot_agent.agent.loop import Agent
from deskpilot_agent.approvals import ApprovalBroker
from deskpilot_agent.config import ProviderConfig, Settings
from deskpilot_agent.tools import ToolResult, default_registry

sys.path.insert(0, str(Path(__file__).parent / "fixtures"))
import fake_claude


def test_claude_gets_drop_block_effort_and_no_temperature():
    p = llm.provider_params("anthropic/claude-opus-5-5")
    assert "temperature" not in p
    assert list(p)[:2] == ["reasoning_effort", "thinking"]  # this order keeps block_binding (LiteLLM detail)
    assert p["thinking"]["block_binding"] == {"prefix_mismatch_behavior": "drop_block"}
    assert p["extra_headers"] == {"anthropic-beta": "thinking-binding-controls-2026-08-01"}
    assert llm.provider_params("gemini/gemini-2.5-flash") == {"temperature": 0.2}  # no caching settings
    assert p["cache_control"] == {"type": "ephemeral"}


def test_router_deployments_carry_their_own_params(monkeypatch):
    monkeypatch.setattr(llm, "get_secret", lambda n: "key")
    s = Settings(providers=[llm.CLAUDE, ProviderConfig(name="gemini", model="gemini/gemini-2.5-flash",
                                                       supports_vision=True)])
    r = llm.build_router(s)
    by_id = {d["model_info"]["id"]: d["litellm_params"] for d in r.model_list}
    assert by_id["claude"]["thinking"]["type"] == "adaptive" and "temperature" not in by_id["claude"]
    assert by_id["gemini"]["temperature"] == 0.2 and "thinking" not in by_id["gemini"]
    assert "claude-vision" in by_id  # Claude can see screenshots


async def test_thinking_block_is_sent_back_before_the_tool_call(monkeypatch):
    fake_claude.requests.clear()
    base = fake_claude.start()
    monkeypatch.setattr(llm, "get_secret", lambda n: "key")
    s = Settings(providers=[ProviderConfig(name="claude", model="anthropic/claude-opus-5-5", api_base=base,
                                           supports_vision=True)])
    reg = default_registry(s)

    async def fake_list_dir(**_):
        return ToolResult(True, "a.txt", "1 entries")

    reg.get("list_dir").run = fake_list_dir

    async def send(*a, **k):
        pass

    agent = Agent(s, llm.build_router(s), reg, send, ApprovalBroker(send, timeout_s=5))
    agent.start("list my files", None)
    await agent._task

    assert len(fake_claude.requests) == 2
    second = fake_claude.requests[1]
    assert second["beta"] == "thinking-binding-controls-2026-08-01"
    assert second["body"]["thinking"]["block_binding"]["prefix_mismatch_behavior"] == "drop_block"
    assert second["body"]["cache_control"] == {"type": "ephemeral"}  # automatic caching of the conversation
    assert second["body"]["system"][-1]["cache_control"] == {"type": "ephemeral"}  # fixed read point
    assert "temperature" not in second["body"]
    assistant = next(m for m in second["body"]["messages"] if m["role"] == "assistant")
    kinds = [b["type"] for b in assistant["content"]]
    assert kinds[0] == "thinking" and "tool_use" in kinds
    assert assistant["content"][0]["signature"] == "SIG0"  # unchanged, as Claude requires
    assert agent.history[-1]["content"] == "Done."


def test_pointing_prefers_gemini_and_falls_back_to_claude(monkeypatch):
    from deskpilot_agent.tools import vision

    gemini = ProviderConfig(name="gemini", model="gemini/gemini-2.5-flash", supports_vision=True)
    monkeypatch.setattr(llm, "get_secret", lambda n: "key")
    assert vision.pointing_provider(Settings(providers=[llm.CLAUDE, gemini])).name == "gemini"
    assert vision.pointing_provider(Settings(providers=[llm.CLAUDE])).name == "claude"
    monkeypatch.setattr(llm, "get_secret", lambda n: None if n == "llm_key:gemini" else "key")
    assert vision.pointing_provider(Settings(providers=[llm.CLAUDE, gemini])).name == "claude"


async def test_pointing_with_claude_never_switches_thinking_off(monkeypatch):
    import litellm

    from deskpilot_agent.tools import vision

    sent = {}

    async def fake_completion(**kw):
        sent.update(kw)

        class M:
            content = '{"point": [500, 250], "label": "Play"}'
        return type("R", (), {"choices": [type("C", (), {"message": M})]})

    monkeypatch.setattr(llm, "get_secret", lambda n: "key")
    monkeypatch.setattr("deskpilot_agent.config.get_secret", lambda n: "key")  # never the real keychain
    monkeypatch.setattr(litellm, "acompletion", fake_completion)
    got = await vision.ask_point(Settings(providers=[llm.CLAUDE]), b"\xff\xd8img", "Play")
    assert got == (250, 500, "Play")
    assert sent["reasoning_effort"] == "low" and "temperature" not in sent
    assert list(sent).index("reasoning_effort") < list(sent).index("thinking")


def test_add_key_puts_claude_first_and_keeps_the_free_ones(monkeypatch, tmp_path):
    from deskpilot_agent import config
    from deskpilot_agent.setup import wizard

    stored = {}
    monkeypatch.setattr(wizard, "set_secret", lambda n, v: stored.__setitem__(n, v))
    monkeypatch.setattr(config, "HOME", tmp_path)
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "config.yaml")
    gemini = ProviderConfig(name="gemini", model="gemini/gemini-2.5-flash", supports_vision=True)
    s = Settings(providers=[gemini])
    wizard.add_key(s, "claude", "sk-test")
    assert stored == {"llm_key:claude": "sk-test"}
    assert [p.name for p in s.providers] == ["claude", "gemini"]
    assert s.providers[0].model == "anthropic/claude-opus-5-5"
    wizard.add_key(s, "claude", "sk-new")  # again: no duplicate
    assert [p.name for p in s.providers] == ["claude", "gemini"]
    assert [p.name for p in Settings.load().providers] == ["claude", "gemini"]  # saved
    wizard.add_key(s, "groq", "g")
    assert [p.name for p in s.providers] == ["claude", "gemini", "groq"]


def test_presets_for_the_desktop_app():
    names = [(p.name, p.model) for p in llm.PROVIDER_PRESETS]
    assert names[:2] == [("claude", "anthropic/claude-opus-5-5"), ("claude", "anthropic/claude-sonnet-5-5")]
    assert {n for n, _ in names} == {"claude", "gemini", "groq", "openrouter", "ollama"}
    assert all(p.supports_vision and p.needs_key for p in llm.PROVIDER_PRESETS if p.name == "claude")
    assert all(not llm.provider_params(p.model).get("temperature") for p in llm.PROVIDER_PRESETS if p.name == "claude")
