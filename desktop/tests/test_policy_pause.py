"""Pausing a phone after repeated refusals, and what the phone is told (it can't change its rules)."""
import os
from pathlib import Path

import pytest

from deskpilot_agent import e2ee, policy
from deskpilot_agent.policy import Policy, PolicyError
from deskpilot_agent.runtime import PAUSED_REFUSES, Runtime

PHONE = "phone-1"
RULES = Policy(folders={"~": "none", "~/Work": "write", "~/Finance": "none"},
               apps={"com.spotify.client": {"level": "write", "name": "Spotify"}, "com.apple.mail": "none"},
               apps_default="view")


@pytest.fixture
def rules(monkeypatch):
    policy.save_all({PHONE: RULES})
    monkeypatch.setattr(e2ee, "load_phones", lambda: {PHONE: object()})
    return RULES


# ---- pausing ----
def test_repeated_refusals_pause_the_phone_and_tell_listeners(rules, monkeypatch):
    monkeypatch.setattr(policy, "PAUSE_AFTER", 3)
    heard = []
    policy.on_pause(lambda pid, why: heard.append((pid, why)))
    for _ in range(2):
        with pytest.raises(PermissionError):
            policy.require(Path.home() / "Finance/x", "read", PHONE, explicit=True)
    assert not policy.for_phone(PHONE).paused
    with pytest.raises(PermissionError):
        policy.require_app(("com.apple.mail",), "read", "Mail", PHONE, explicit=True)
    paused = policy.for_phone(PHONE)
    assert paused.paused and "3 blocked actions" in paused.paused_reason and "Mail" in paused.paused_reason
    assert heard == [(PHONE, paused.paused_reason)]


def test_a_paused_phone_gets_nothing(rules):
    policy.pause(PHONE, "test")
    p = policy.for_phone(PHONE)
    assert not p.allows(Path.home() / "Work/a.txt", "view")
    assert p.app_level(("com.spotify.client",)) == "none"
    assert policy.input_blocked(PHONE, (1, 1)) is not None
    assert policy.screen_app_level(("com.spotify.client",)) == "none"  # the live screen goes dark too


def test_even_a_full_access_phone_can_be_paused(monkeypatch):
    monkeypatch.setattr(e2ee, "load_phones", lambda: {"p2": object()})
    policy.pause("p2", "from the panel")
    assert not policy.for_phone("p2").unrestricted()
    assert policy.input_blocked("p2", None) is not None


def test_resuming_needs_the_computer(rules):
    policy.pause(PHONE, "test")
    with pytest.raises(PolicyError):
        policy.resume(PHONE, lambda why: False)
    assert policy.for_phone(PHONE).paused
    asked = []
    policy.resume(PHONE, lambda why: asked.append(why) or True)
    assert not policy.for_phone(PHONE).paused and "resume" in asked[0]


# ---- what the phone is told ----
def test_the_phone_sees_its_rules_without_hidden_names(rules):
    v = policy.phone_view(PHONE)
    assert set(v["folders"]) == {f"~{os.sep}Work"}  # ~ and ~/Finance are hidden: not named (shown the OS's way)
    assert set(v["apps"]) == {"com.spotify.client"}
    assert v["can"]["take_over"] and not v["can"]["shell"] and not v["can"]["send_files"]
    policy.pause(PHONE, "test")
    v = policy.phone_view(PHONE)
    assert v["paused"] and not v["can"]["chat"] and not v["can"]["take_over"]


# ---- the runtime ----
class FakeLink:
    def __init__(self):
        self.sent = []
        self.phones = {PHONE: type("P", (), {"name": "Pixel"})()}

    async def receive(self, env):
        return env

    async def send(self, type_, payload=None, sid=None, to=None):
        self.sent.append((type_, payload, to))


def runtime():
    rt = Runtime.__new__(Runtime)  # no network: only what on_message needs
    rt.link, rt._policy_sent, rt._bg, rt._loop = FakeLink(), {}, set(), None
    from deskpilot_agent.config import Settings

    rt.settings = Settings()
    return rt


async def test_a_paused_phone_is_refused(rules):
    policy.pause(PHONE, "test")
    rt = runtime()
    await rt.on_message({"type": "chat.user", "payload": {"text": "hi"}, "phone": PHONE})
    assert rt.link.sent[-1][0] == "error" and rt.link.sent[-1][1]["code"] == "paused"
    assert "chat.user" in PAUSED_REFUSES and "stream.start" in PAUSED_REFUSES


async def test_a_phone_cant_change_its_own_rules(rules):
    """Rules are set on the computer only: a phone asking for anything is ignored."""
    rt = runtime()
    await rt.on_message({"type": "policy.request", "payload": {"preset": "owner"}, "phone": PHONE})
    assert rt.link.sent == [] and not policy.for_phone(PHONE).full_access


async def test_rule_changes_reach_the_phone_once(rules):
    rt = runtime()
    await rt._send_policy(PHONE)
    await rt._send_policy(PHONE)
    assert [t for t, _, _ in rt.link.sent] == ["policy.state"]
    policy.change(PHONE, policy.presets()["guest"], lambda why: True)
    await rt._send_policy(PHONE)
    assert [t for t, _, _ in rt.link.sent] == ["policy.state", "policy.state"]


async def test_the_agents_own_refusals_count_too(rules, monkeypatch):
    """The agent knows the rules and often refuses without trying a tool; those refusals still count."""
    from deskpilot_agent.config import Settings
    from deskpilot_agent.tools.meta import RulesRefusal

    monkeypatch.setattr(policy, "PAUSE_AFTER", 2)
    policy.use_phone(PHONE)
    tool = RulesRefusal(Settings())
    r = await tool.run("list ~/Documents")
    assert r.ok and not policy.for_phone(PHONE).paused
    r = await tool.run("list ~/Documents")
    assert "now paused" in r.output and policy.for_phone(PHONE).paused
    assert "asked: list ~/Documents" in policy.for_phone(PHONE).paused_reason


async def test_refusals_dont_count_for_a_full_access_phone(monkeypatch):
    from deskpilot_agent.config import Settings
    from deskpilot_agent.tools.meta import RulesRefusal

    monkeypatch.setattr(policy, "PAUSE_AFTER", 1)
    policy.use_phone("phone-without-rules")
    await RulesRefusal(Settings()).run("anything")
    assert not policy.for_phone("phone-without-rules").paused


def test_the_agent_is_told_to_report_refusals(rules):
    assert "report_rules_refusal" in policy.for_phone(PHONE).describe()


def test_resuming_lists_only_what_really_loosens(rules):
    policy.pause(PHONE, "test")
    paused = policy.for_phone(PHONE)
    unpaused = paused.model_copy(update={"paused": False, "paused_reason": ""})
    assert policy.loosening(paused, unpaused) == ["resume after being paused"]
    more = Policy.model_validate({**unpaused.model_dump(), "apps_default": "write"})
    assert policy.loosening(paused, more) == ["resume after being paused", "other apps: view → write"]


def test_loosening_a_paused_phone_still_needs_the_computer(rules):
    """Found on Windows: saving looser rules while a phone was paused skipped confirmation, and the resume prompt
    then said only "resume after being paused". Each loosening is confirmed when it's made."""
    policy.pause(PHONE, "test")
    paused = policy.for_phone(PHONE)
    looser = paused.model_copy(update={"apps_default": "write"})
    assert any("other apps" in x for x in policy.loosening(paused, looser))
    stricter = paused.model_copy(update={"folders": {}})
    assert policy.loosening(paused, stricter) == []
    # pausing alone isn't loosening; resuming is
    assert policy.loosening(RULES, paused) == []
    assert policy.loosening(paused, RULES)[0] == "resume after being paused"
