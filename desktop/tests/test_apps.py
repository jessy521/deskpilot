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
