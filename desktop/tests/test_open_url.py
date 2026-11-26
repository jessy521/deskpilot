"""open_url reuses the browser window that's already open; running apps are found by bundle ID too."""
import pytest

from deskpilot_agent.config import Settings
from deskpilot_agent.tools import apps, discovery
from deskpilot_agent.tools.apps import OpenURL, reuse_window_script
from deskpilot_agent.tools.discovery import Found, Running


def test_scripts_for_known_browsers():
    brave = reuse_window_script("Brave Browser")
    assert 'tell application "Brave Browser"' in brave and "make new tab" in brave
    assert "count of windows) is 0" in brave  # a new window only when there's none
    assert '"brave://newtab"' in brave  # an empty new-tab page is reused
    assert "make new tab" in reuse_window_script("Safari")
    assert reuse_window_script("Firefox") is None  # unknown scripting: plain `open -a`
    assert '"' not in reuse_window_script('Google Chrome"').split("tell application ")[1].split("\n")[0][1:-1]


@pytest.fixture
def mac(monkeypatch):
    monkeypatch.setattr(apps, "IS_MAC", True)
    monkeypatch.setattr(apps, "IS_WINDOWS", False)
    monkeypatch.setattr(discovery, "exact_app", lambda n: Found(n, "app", f"/Applications/{n}.app"))
    calls = []

    def runner(result):
        async def _run(*args, timeout=30):
            calls.append(args)
            return result(args)
        return _run
    return calls, runner


async def test_open_url_uses_the_existing_window(mac, monkeypatch):
    calls, runner = mac
    monkeypatch.setattr(apps, "_run", runner(lambda a: (0, "ok")))
    r = await OpenURL(Settings()).run(url="https://www.youtube.com", browser="Brave Browser")
    assert r.ok and len(calls) == 1 and calls[0][0] == "osascript" and calls[0][-1] == "https://www.youtube.com"


async def test_open_url_falls_back_to_open_when_scripting_fails(mac, monkeypatch):
    calls, runner = mac
    monkeypatch.setattr(apps, "_run", runner(lambda a: (1, "not allowed") if a[0] == "osascript" else (0, "")))
    r = await OpenURL(Settings()).run(url="https://x.com", browser="Brave Browser")
    assert r.ok and calls[1] == ("open", "-a", "/Applications/Brave Browser.app", "https://x.com")


async def test_open_url_without_a_browser_uses_the_default_one(mac, monkeypatch):
    calls, runner = mac
    monkeypatch.setattr(apps, "_run", runner(lambda a: (0, "ok")))
    monkeypatch.setattr(apps, "default_browser", lambda: "/Applications/Google Chrome.app")
    r = await OpenURL(Settings()).run(url="https://x.com")
    assert r.ok and 'tell application "Google Chrome"' in calls[0][2]


def test_running_app_found_by_bundle_id(monkeypatch):
    running = [Running("Code", 707, "com.microsoft.VSCode"), Running("Brave Browser", 704, "com.brave.Browser")]
    monkeypatch.setattr(discovery, "exact_app",
                        lambda n: Found("Visual Studio Code", "app", "/Applications/Visual Studio Code.app"))
    monkeypatch.setattr(discovery, "bundle_id", lambda p: "com.microsoft.VSCode")
    assert discovery.find_running("Visual Studio Code", running).name == "Code"
    assert discovery.find_running("Brave Browser", running).pid == 704
