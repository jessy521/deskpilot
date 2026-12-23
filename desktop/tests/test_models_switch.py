"""Waiting never needs approval, and the phone can pick the main model among those with a key here."""
import pytest

from deskpilot_agent.agent import models
from deskpilot_agent.config import Settings
from deskpilot_agent.tools import shell
from deskpilot_agent.tools.meta import Wait
from deskpilot_agent.tools.shell import RunShell


@pytest.mark.parametrize("cmd, risk", [
    ("sleep 3; echo done", "low"), ("sleep 4 && echo ok", "low"), ("sleep 2", "low"),
    ("sleep 3; rm -rf x", "high"), ("sleep 100", "high"), ("sleep 2; echo $(whoami)", "high"),
])
def test_a_plain_wait_in_the_shell_needs_no_approval(cmd, risk, monkeypatch):
    monkeypatch.setattr(shell, "IS_WINDOWS", False)  # the rule is for zsh; CI also runs on Windows
    assert RunShell(Settings()).risk_for({"command": cmd}) == risk


@pytest.mark.parametrize("cmd", ["sleep 2", "sleep 3; echo done", "sleep 4 && echo ok"])
def test_on_windows_a_wait_in_the_shell_still_asks(cmd, monkeypatch):
    monkeypatch.setattr(shell, "IS_WINDOWS", True)  # PowerShell: the wait tool is the way to wait there
    assert RunShell(Settings()).risk_for({"command": cmd}) == "high"


async def test_wait_tool_is_low_risk_and_capped(monkeypatch):
    slept = []

    async def fake_sleep(s):
        slept.append(s)

    monkeypatch.setattr("deskpilot_agent.tools.meta.asyncio.sleep", fake_sleep)
    w = Wait(Settings())
    assert w.risk == "low"
    r = await w.run(seconds=999)
    assert r.ok and slept == [30.0]


@pytest.fixture
def keys(tmp_path, monkeypatch):
    monkeypatch.setattr("deskpilot_agent.config.CONFIG_PATH", tmp_path / "config.yaml", raising=False)
    monkeypatch.setattr(Settings, "load", classmethod(lambda cls: Settings()), raising=False)
    saved: list[Settings] = []
    monkeypatch.setattr(Settings, "save", lambda self: saved.append(self))
    have: dict[str, str] = {}
    monkeypatch.setattr(models, "get_secret", have.get)
    return have, saved


def test_without_a_cloud_key_the_phone_is_told_how_to_add_one(keys):
    view = models.state(Settings())
    assert view["cloud"] is False and "Models and keys" in view["hint"]
    assert not any(o["ready"] for o in view["options"] if o["model"].startswith("anthropic/"))


def test_the_phone_picks_a_model_with_a_key_and_the_rest_stay_as_fallbacks(keys):
    have, saved = keys
    have["llm_key:groq"] = "k"
    with pytest.raises(ValueError, match="no key"):
        models.set_main("anthropic/claude-sonnet-5-5")
    s = models.set_main("groq/llama-3.3-70b-versatile")
    assert s.providers[0].name == "groq" and len({p.name for p in s.providers}) == len(s.providers)
    assert saved and models.state(s)["main"]["label"].startswith("Llama")
    with pytest.raises(ValueError, match="unknown"):
        models.set_main("evil/model")
