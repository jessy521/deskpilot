import pytest

from deskpilot_agent.config import Settings
from deskpilot_agent.tools import apps, discovery
from deskpilot_agent.tools.discovery import Found
from deskpilot_agent.tools.meta import HandOver, SuggestReplies

APPS = [Found(n, "app", f"/Applications/{n}.app") for n in
        ("Claude", "Claude Code URL Handler", "Google Chrome", "Spotify", "Visual Studio Code", "Photos", "Calculator")]
CLIS = [Found(n, "cli", f"/usr/local/bin/{n}") for n in ("claude", "code", "uri-encode", "xcodeproj")]


@pytest.fixture(autouse=True)
def fake_install(monkeypatch):
    monkeypatch.setattr(discovery, "installed_apps", lambda: APPS)
    monkeypatch.setattr(discovery, "cli_tools", lambda: CLIS)


def names(query):
    return [(f.name, f.kind) for f, _ in discovery.find(query)]


def test_claude_code_offers_desktop_app_and_cli_but_not_helper_first():
    got = names("claude code")
    assert got[:2] == [("Claude", "app"), ("claude", "cli")]


@pytest.mark.parametrize("query,expected", [
    ("spotfy", "Spotify"), ("gogle chrome", "Google Chrome"), ("chrome", "Google Chrome"),
    ("vscode", "Visual Studio Code"), ("calc", "Calculator"),
])
def test_typos_aliases_and_prefixes(query, expected):
    assert names(query)[0] == (expected, "app")


def test_exact_app_is_case_insensitive_and_alias_aware():
    assert discovery.exact_app("spotify").name == "Spotify"
    assert discovery.exact_app("Chrome").name == "Google Chrome"
    assert discovery.exact_app("Claude Code") is None


async def test_open_app_unknown_name_returns_suggestions_not_a_guess(monkeypatch):
    monkeypatch.setattr(apps, "IS_MAC", True)
    r = await apps.OpenApp(Settings()).run("Claude Code")
    assert not r.ok and "Claude" in r.output and "claude" in r.output and "suggest_replies" in r.output


async def test_meta_tools_carry_ui_extras():
    r = await SuggestReplies(Settings()).run(["Claude desktop app", "Claude Code in Terminal", "", "a", "b"])
    assert r.meta["options"] == ["Claude desktop app", "Claude Code in Terminal", "a", "b"]
    h = await HandOver(Settings()).run("Spotify has no Play button I can reach")
    assert h.meta["handover"].startswith("Spotify")
    assert SuggestReplies.ui_hidden and HandOver.ui_hidden


LSAPPINFO = '''
 7) "Finder" ASN:0x0-0x1001:
    bundleID="com.apple.finder"
    pid = 512 type="Foreground" flavor=3
 8) "Notes" ASN:0x0-0x3b50b4d:
    bundleID="com.apple.Notes"
    pid = 85624 type="Foreground" flavor=3 Version="3146"
 9) "com.apple.Notes.HTMLConverter" ASN:0x0-0x3b53b50:
    pid = 86391 !signalled type="BackgroundOnly" flavor=2
10) "Google Chrome" ASN:0x0-0x2:
    bundleID="com.google.Chrome"
    pid = 777 type="Foreground"
'''


def test_running_apps_parsed_live_and_background_helpers_skipped():
    apps = discovery.parse_lsappinfo(LSAPPINFO)
    assert [(a.name, a.pid) for a in apps] == [("Finder", 512), ("Notes", 85624), ("Google Chrome", 777)]
    assert discovery.find_running("notes", apps).pid == 85624
    assert discovery.find_running("chrome", apps).name == "Google Chrome"  # alias
    assert discovery.find_running("Spotify", apps) is None


@pytest.mark.parametrize("script,risk", [
    ('tell application "Notes" to make new note with properties {body:"<div>a1</div><div>a2</div>"}', "medium"),
    ('tell application "Notes" to delete note "x"', "high"),
    ('tell application "Notes" to make new note\ntell application "Mail" to make new outgoing message', "high"),
    ('do shell script "rm -rf ~/x"', "high"),
    ('tell application "System Events" to keystroke "q" using command down', "high"),
])
def test_applescript_risk_one_app_shares_its_approval(script, risk):
    t = apps.RunAppleScript(Settings())
    assert t.risk_for({"script": script}) == risk
    if risk == "medium":
        assert t.approval_scope({"script": script}) == "app:notes"
        assert "Notes" in t.approval_reason({"script": script})
    else:
        assert t.approval_scope({"script": script}) is None


def test_lock_asks_first_wake_and_status_dont():
    from deskpilot_agent.tools.system import ScreenLock

    t = ScreenLock(Settings())
    assert t.risk_for({"action": "lock"}) == "medium" and "password" in t.approval_reason({"action": "lock"})
    assert t.risk_for({"action": "wake"}) == "low" and t.risk_for({"action": "status"}) == "low"


@pytest.mark.parametrize("asleep,locked,wakes", [(True, False, True), (False, True, True), (False, False, False)])
async def test_opening_the_live_view_wakes_a_dark_or_locked_mac(monkeypatch, asleep, locked, wakes):
    from deskpilot_agent.runtime import Runtime
    from deskpilot_agent.tools import system

    woke = []
    monkeypatch.setattr(system, "display_asleep", lambda: asleep)
    monkeypatch.setattr(system, "is_locked", lambda: locked)
    monkeypatch.setattr(system, "wake_display", lambda: woke.append(True))
    await Runtime._wake_if_dark(None)  # uses no instance state
    assert bool(woke) is wakes
