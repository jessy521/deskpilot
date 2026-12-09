"""Per-phone permission rules: folder levels, the tools that honour them, and laptop-only loosening."""
import asyncio
import json
from pathlib import Path

import pytest

from deskpilot_agent import policy
from deskpilot_agent.agent.loop import Agent
from deskpilot_agent.approvals import ApprovalBroker
from deskpilot_agent.config import Settings
from deskpilot_agent.policy import FolderRule, Policy, PolicyError
from deskpilot_agent.tools import default_registry
from deskpilot_agent.tools.files import ListDir, ReadFile, WriteFile
from deskpilot_agent.tools.search import FindFiles, SearchFiles
from deskpilot_agent.transfer import FileTransfers

PHONE = "phone-1"


@pytest.fixture
def tree(tmp_path):
    """tmp/home with Work (write), Work/Contracts (read), Finance (none), Photos (view)."""
    home = (tmp_path / "home").resolve()
    for d in ("Work/Contracts", "Finance", "Photos", "Other"):
        (home / d).mkdir(parents=True)
    (home / "Work/plan.txt").write_text("plan: secret word banana")
    (home / "Work/Contracts/nda.txt").write_text("banana contract")
    (home / "Finance/tax.txt").write_text("banana money")
    (home / "Photos/cat.txt").write_text("banana cat")
    (home / "Other/x.txt").write_text("banana other")
    (home / "Work/link.txt").symlink_to(home / "Finance/tax.txt")
    rules = Policy(folders={str(home): "none", str(home / "Work"): "write", str(home / "Work/Contracts"): "read",
                            str(home / "Photos"): "view"})
    policy.save_all({PHONE: rules})
    policy.use_phone(PHONE)
    settings = Settings(allowed_roots=[str(tmp_path)], blocked_paths=[])
    return home, settings


# ---- the rules themselves ----
def test_deepest_rule_wins_and_unlisted_is_none(tree):
    home, _ = tree
    rules = policy.for_phone(PHONE)
    assert rules.rule_for(home / "Work/a.txt").level == "write"
    assert rules.rule_for(home / "Work/Contracts/deep/b.txt").level == "read"
    assert rules.rule_for(home / "Finance/tax.txt").level == "none"
    assert rules.rule_for(Path("/somewhere/else")).level == "none"
    assert rules.opens_inside(home, "write") and not rules.opens_inside(home / "Finance", "view")


@pytest.mark.skipif(not policy.CASE_INSENSITIVE, reason="case-sensitive file system")
def test_paths_match_regardless_of_case(tree):
    home, _ = tree
    assert policy.for_phone(PHONE).rule_for(home / "WORK/Plan.txt").level == "write"


def test_no_rules_means_full_access_and_no_phone_means_the_computer_itself():
    assert policy.for_phone("unknown-phone").unrestricted()
    assert policy.for_phone(None).unrestricted()
    assert not policy.presets()["trusted"].unrestricted()  # any folder rule at all: the shell stays off
    assert policy.loosening(policy.presets()["trusted"], policy.OWNER)  # back to full access needs a person


def test_loosening_is_found_at_every_level():
    base = Policy(folders={"/a": "write", "/a/b": "read"})
    assert policy.loosening(base, Policy(folders={"/a": "read", "/a/b": "view"})) == []  # stricter
    assert policy.loosening(base, Policy(folders={"/a": "write", "/a/b": "write"}))  # b up
    assert policy.loosening(base, Policy(folders={"/a": "write"}))  # dropping b's rule gives it a's write
    assert policy.loosening(base, Policy(folders={"/a": "write", "/a/b": "read", "/c": "view"}))  # new folder
    assert policy.loosening(base, Policy(folders={"/a": {"level": "write", "delete": True}, "/a/b": "read"}))
    assert policy.loosening(base, Policy(folders={"/a": "write", "/a/b": "read", "/a/b/c": "none"})) == []


def test_the_agent_is_told_the_rules_but_not_the_hidden_folders(tree):
    text = policy.for_phone(PHONE).describe()
    assert "Work" in text and "read only" in text and "Finance" not in text
    assert policy.OWNER.describe() == ""


# ---- storage ----
def test_a_file_changed_behind_our_back_locks_everyone_out(tree):
    home, _ = tree
    data = json.loads(policy.POLICY_PATH.read_text())
    data["phones"][PHONE]["folders"][str(home)] = {"level": "write", "delete": True}
    policy.POLICY_PATH.write_text(json.dumps(data))
    assert policy.load_all() is None
    assert policy.for_phone(PHONE) == policy.LOCKDOWN
    assert policy.for_phone("other-phone") == policy.LOCKDOWN


def test_deleting_the_file_doesnt_give_full_access(tree):
    policy.POLICY_PATH.unlink()
    assert policy.for_phone(PHONE) == policy.LOCKDOWN


def test_tightening_applies_without_asking_loosening_needs_confirmation():
    asked = []
    home = Path.home()
    policy.change(PHONE, Policy(folders={"~": "view"}), lambda why: asked.append(why) or False)  # from full
    assert asked == [] and policy.for_phone(PHONE).rule_for(home / "x").level == "view"

    with pytest.raises(PolicyError):
        policy.change(PHONE, Policy(folders={"~": "read"}), lambda why: asked.append(why) or False)
    assert len(asked) == 1 and "view → read" in asked[0]
    assert policy.for_phone(PHONE).rule_for(home / "x").level == "view"

    saved = policy.change(PHONE, Policy(folders={"~": "read"}), lambda why: True)
    assert saved.version == 2 and policy.for_phone(PHONE).rule_for(home / "x").level == "read"

    with pytest.raises(PolicyError):  # removing the rules = full access = loosening
        policy.change(PHONE, None, lambda why: False)


# ---- confirming at the computer ----
def test_with_a_phone_online_only_touch_id_counts(monkeypatch):
    monkeypatch.setattr(policy, "IS_MAC", True)
    monkeypatch.setattr(policy, "IS_WINDOWS", False)
    policy.mark_phone_online(True)
    assert policy.phone_online()

    monkeypatch.setattr(policy, "_mac_auth", lambda reason, biometric: True if biometric else None)
    assert policy.confirm_local("why")  # Touch ID: a phone can't do that remotely

    monkeypatch.setattr(policy, "_mac_auth", lambda reason, biometric: None)  # no Touch ID on this Mac
    with pytest.raises(PolicyError, match="Close Lapwing on the phone"):
        policy.confirm_local("why", ask=lambda _: True)

    policy.mark_phone_online(False)
    assert policy.confirm_local("why", ask=lambda _: True) is False  # falls to the password (unavailable here)


def test_a_dead_agents_online_mark_doesnt_count(tmp_path):
    policy.PHONE_ONLINE.write_text("999999")
    assert not policy.phone_online()


# ---- tools honour the rules ----
async def test_list_dir_hides_hidden_entries_but_shows_the_way_to_allowed_ones(tree):
    home, settings = tree
    r = await ListDir(settings).run(str(home / "Work"))
    assert r.ok and "plan.txt" in r.output and "Contracts" in r.output
    assert "link.txt" not in r.output  # points into Finance
    r = await ListDir(settings).run(str(home))  # home itself is hidden...
    assert not r.ok and "isn't available" in r.output
    r = await ListDir(settings).run(str(home / "Finance"))
    assert not r.ok


async def test_levels_gate_reading_and_writing(tree):
    home, settings = tree
    assert (await ReadFile(settings).run(str(home / "Work/plan.txt"))).ok
    assert (await ReadFile(settings).run(str(home / "Work/Contracts/nda.txt"))).ok
    r = await ReadFile(settings).run(str(home / "Photos/cat.txt"))
    assert not r.ok and "may only see file names" in r.output
    assert not (await ReadFile(settings).run(str(home / "Finance/tax.txt"))).ok
    assert not (await ReadFile(settings).run(str(home / "Work/link.txt"))).ok  # the link's target decides

    assert (await WriteFile(settings).run(str(home / "Work/new.txt"), "x")).ok
    r = await WriteFile(settings).run(str(home / "Work/Contracts/new.txt"), "x")
    assert not r.ok and "only read files" in r.output
    assert not (home / "Work/Contracts/new.txt").exists()


async def test_searches_only_see_what_they_may(tree):
    home, settings = tree
    found = (await FindFiles(settings).run("*.txt", str(home))).output
    assert "plan.txt" in found and "nda.txt" in found and "cat.txt" in found  # names: view is enough
    assert "tax.txt" not in found and "x.txt" not in found and "link.txt" not in found

    hits = (await SearchFiles(settings).run("banana", str(home))).output
    assert "plan.txt" in hits and "nda.txt" in hits
    assert "cat.txt" not in hits  # view only: contents aren't read
    assert "tax.txt" not in hits and "x.txt" not in hits

    assert not (await FindFiles(settings).run("*", str(home / "Finance"))).ok


async def test_the_shell_is_off_for_a_restricted_phone(tree):
    sent = []

    async def send(type_, payload=None, session_id=None):
        sent.append((type_, payload))

    _, settings = tree
    agent = Agent(settings, router=None, tools=default_registry(settings), send=send,
                  approvals=ApprovalBroker(send, timeout_s=30))
    turns = iter([
        {"role": "assistant", "content": None, "tool_calls": [{"id": "c1", "type": "function", "function": {
            "name": "run_shell", "arguments": '{"command": "cat ~/Finance/tax.txt"}'}}]},
        {"role": "assistant", "content": "It's blocked by the rules."},
    ])

    async def fake_turn(_sid):
        return next(turns), "fake"

    agent._llm_turn = fake_turn
    agent.start("show my tax file", None, PHONE)
    await agent._task
    assert not any(t == "approval.request" for t, _ in sent)  # not even offered to the phone
    reply = next(m for m in agent.history if m["role"] == "tool")
    assert "off for this phone" in reply["content"]
    assert "Permission rules for this phone" in agent.history[1]["content"]


async def test_the_shell_still_asks_for_a_phone_with_full_access(tree):
    sent = []

    async def send(type_, payload=None, session_id=None):
        sent.append((type_, payload))

    _, settings = tree
    agent = Agent(settings, router=None, tools=default_registry(settings), send=send,
                  approvals=ApprovalBroker(send, timeout_s=30))

    async def fake_turn(_sid):
        return {"role": "assistant", "content": None, "tool_calls": [{"id": "c1", "type": "function", "function": {
            "name": "run_shell", "arguments": '{"command": "uptime && date"}'}}]}, "fake"

    agent._llm_turn = fake_turn
    agent.start("run it", None, "phone-without-rules")
    for _ in range(50):
        if any(t == "approval.request" for t, _ in sent):
            break
        await asyncio.sleep(0.01)
    assert any(t == "approval.request" for t, _ in sent)
    agent.cancel()


async def test_a_phone_that_may_not_write_cant_upload(tree, tmp_path):
    home, _ = tree
    out = []
    comp = FileTransfers(None, folder=home / "Photos")

    async def comp_send(type_, payload=None, sid=None, to=None):
        out.append((type_, payload))

    comp._send = comp_send
    await comp.handle("file.offer", {"id": "f1", "name": "a.txt", "size": 3}, None, PHONE)
    assert out[0][0] == "file.reject" and "isn't allowed" in out[0][1]["error"]

    comp.folder = home / "Work"
    await comp.handle("file.offer", {"id": "f2", "name": "a.txt", "size": 3}, None, PHONE)
    assert out[1][0] == "file.accept"
    comp._abort_upload("f2", "test over")


def test_folder_rule_shorthand():
    p = Policy(folders={"/a": "read", "/b": {"level": "write", "delete": True}})
    assert p.folders["/a"] == FolderRule(level="read")
    assert p.folders["/b"].delete


def test_the_agent_is_told_when_a_browser_is_asking():
    from deskpilot_agent.agent.prompts import task_context

    assert "web browser" in task_context("", "browser")
    assert "web browser" not in task_context("", "phone")
