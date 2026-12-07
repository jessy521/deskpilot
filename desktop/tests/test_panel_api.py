"""The desktop panel's JSON bridge: reads and writes go to the agent's own config and keychain."""
import io
import json

import pytest

from deskpilot_agent import config, panel_api


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A throwaway ~/.deskpilot and keychain, so tests never touch the real ones."""
    monkeypatch.setattr(config, "HOME", tmp_path)
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "config.yaml")
    monkeypatch.setattr(config, "AUDIT_LOG", tmp_path / "audit.log")
    secrets: dict[str, str] = {}
    monkeypatch.setattr(config, "get_secret", lambda n: secrets.get(n))
    monkeypatch.setattr(panel_api, "get_secret", lambda n: secrets.get(n))
    monkeypatch.setattr(panel_api, "set_secret", lambda n, v: secrets.__setitem__(n, v))
    return tmp_path, secrets


def run(cmd, args=None, monkeypatch=None):
    out = io.StringIO()
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(args or {})))
    monkeypatch.setattr("sys.stdout", out)
    code = panel_api.main([cmd])
    return code, json.loads(out.getvalue().strip().splitlines()[-1])


def test_switch_main_model_and_save_a_key(home, monkeypatch):
    _, secrets = home
    code, r = run("set_providers", {"providers": [{"name": "claude"}, {"name": "gemini"}]}, monkeypatch)
    assert code == 0 and [p["name"] for p in r["result"]["providers"]] == ["claude", "gemini"]
    assert r["result"]["providers"][0]["model"] == "anthropic/claude-opus-5-5"  # filled from the preset
    assert r["result"]["providers"][0]["has_key"] is False

    run("set_key", {"name": "claude", "key": "sk-ant-test"}, monkeypatch)
    assert secrets == {"llm_key:claude": "sk-ant-test"}
    _, m = run("models", {}, monkeypatch)
    assert m["result"]["providers"][0]["has_key"] is True
    assert "sk-ant" not in json.dumps(m)  # keys never come back out

    # Sonnet is the same provider ("claude", same key the agent reads), just another model
    _, r = run("set_providers", {"providers": [{"name": "claude", "model": "anthropic/claude-sonnet-5-5"},
                                               {"name": "gemini"}]}, monkeypatch)
    first = r["result"]["providers"][0]
    assert first["has_key"] is True and first["label"] == "Claude Sonnet 5.5"
    assert config.Settings.load().providers[0].model == "anthropic/claude-sonnet-5-5"
    _, m2 = run("models", {}, monkeypatch)
    assert "anthropic/claude-opus-5-5" in [x["model"] for x in m2["result"]["presets"]]  # offered to swap back


def test_saved_key_is_the_one_the_agent_reads(home, monkeypatch):
    from deskpilot_agent.agent import llm

    _, secrets = home
    monkeypatch.setattr(llm, "get_secret", lambda n: secrets.get(n))
    run("set_providers", {"providers": [{"name": "claude", "model": "anthropic/claude-sonnet-5-5"}]}, monkeypatch)
    run("set_key", {"name": "claude", "key": "sk-ant-test"}, monkeypatch)
    router = llm.build_router(config.Settings.load())
    assert router.model_list[0]["litellm_params"]["model"] == "anthropic/claude-sonnet-5-5"


def test_bad_provider_lists_are_refused(home, monkeypatch):
    assert run("set_providers", {"providers": []}, monkeypatch)[1]["ok"] is False
    assert run("set_providers", {"providers": [{"name": "gemini"}, {"name": "gemini"}]}, monkeypatch)[1]["ok"] is False


def test_settings_are_validated(home, monkeypatch):
    code, r = run("set_settings", {"max_agent_steps": 30, "remote_control": False, "device_id": "nope"}, monkeypatch)
    assert code == 0 and r["result"]["max_agent_steps"] == 30 and r["result"]["remote_control"] is False
    assert config.Settings.load().device_id is None  # not an editable field
    assert run("set_settings", {"max_agent_steps": "lots"}, monkeypatch)[1]["ok"] is False


def test_mcp_servers(home, monkeypatch):
    _, r = run("mcp_save", {"name": "files", "command": "npx", "args": ["-y", "server"]}, monkeypatch)
    assert r["result"]["servers"][0]["name"] == "files"
    assert run("mcp_save", {"name": "empty"}, monkeypatch)[1]["ok"] is False
    _, r = run("mcp_remove", {"name": "files"}, monkeypatch)
    assert r["result"]["servers"] == []


def test_activity_is_newest_first_and_searchable(home, monkeypatch):
    tmp, _ = home
    (tmp / "audit.log").write_text("\n".join(json.dumps({"t": f"2026-11-26T22:0{i}:00", "tool": t, "args": {}})
                                             for i, t in enumerate(["open_url", "screen_click", "open_url"])) + "\n")
    _, r = run("audit", {"limit": 10}, monkeypatch)
    assert [e["t"][14:16] for e in r["result"]["entries"]] == ["02", "01", "00"]
    _, r = run("audit", {"query": "screen"}, monkeypatch)
    assert [e["tool"] for e in r["result"]["entries"]] == ["screen_click"]


def test_unknown_command(home, monkeypatch):
    code, r = run("rm_rf", {}, monkeypatch)
    assert code == 1 and r["ok"] is False


def test_windows_agent_process_is_recognised():
    agent = panel_api._is_agent_command
    assert agent('"C:\\Users\\j\\AppData\\Local\\Programs\\Lapwing\\lapwing-cli.exe" run')
    assert agent("C:\\lapwing\\desktop\\.venv\\Scripts\\python.exe -m deskpilot_agent run")
    assert not agent('"C:\\Programs\\Lapwing\\lapwing-cli.exe" panel-api overview')
    assert not agent('"C:\\Programs\\Lapwing\\lapwing-cli.exe" --multiprocessing-fork parent_pid=1 pipe_handle=2')
    assert not agent("python.exe -m deskpilot_agent runtime_check")


def test_windows_restart_asks_the_tray(home, monkeypatch):
    tmp, _ = home
    pids = iter([[10], [10], [11]])
    monkeypatch.setattr(panel_api, "_agent_pids", lambda: next(pids, [11]))
    monkeypatch.setattr(panel_api, "_tray_running", lambda: True)
    monkeypatch.setattr(panel_api.time, "sleep", lambda s: None)
    monkeypatch.setattr(panel_api, "agent_status", lambda: {"running": True})
    assert panel_api._restart_windows()["restarted"] is True
    assert (tmp / panel_api.RESTART_REQUEST).exists()  # the tray picks it up and deletes it


def test_windows_agent_pid_file(home, monkeypatch):
    import subprocess

    tmp, _ = home
    (tmp / panel_api.AGENT_PID).write_text("4242")
    seen = []

    def fake_run(cmd, **kw):
        seen.append(cmd[0])
        return subprocess.CompletedProcess(cmd, 0, stdout='"lapwing-cli.exe","4242","Console","1","90,000 K"\n')
    monkeypatch.setattr(panel_api.subprocess, "run", fake_run)
    assert panel_api._windows_agent_pids() == [4242] and seen == ["tasklist"]  # no PowerShell search


def test_serve_answers_each_request_by_id(home, monkeypatch):
    reqs = [{"id": 1, "cmd": "settings"}, {"id": 2, "cmd": "rm_rf"}, {"id": 3, "cmd": "pair"}]
    out = io.StringIO()
    monkeypatch.setattr("sys.stdin", io.StringIO("\n".join(json.dumps(r) for r in reqs) + "\nnot json\n"))
    monkeypatch.setattr("sys.stdout", out)
    assert panel_api.main(["serve"]) == 0
    got = {m["id"]: m for m in map(json.loads, out.getvalue().splitlines())}
    assert got[1]["ok"] and "max_agent_steps" in got[1]["result"]
    assert not got[2]["ok"] and not got[3]["ok"] and len(got) == 3


def test_the_pairing_qr_scales_to_its_box(monkeypatch):
    """A browser's pairing link is long, so its code is bigger than a phone's: with a fixed width/height the panel
    cropped it (only one corner square showed, nothing could scan it). It must carry a viewBox only."""
    import re

    from deskpilot_agent import e2ee, pair

    events = []
    link = "https://deskpilot.duckdns.org/app/pair#v=1&u=https%3A%2F%2Fdeskpilot.duckdns.org&o=" + "o" * 36 + \
           "&t=" + "t" * 24 + "&x=" + "x" * 22 + "&k=" + "k" * 43 + "&n=vivobook"

    async def fake_pair(settings, show, **_):
        show(link, 0)
        return e2ee.Phone(id="b1", name="Edge on Windows", pub="", key="", added=0, kind="browser")

    monkeypatch.setattr(pair, "pair", fake_pair)
    panel_api.pair({"kind": "browser", "preset": "guest"}, events.append)
    svg = events[0]["svg"]
    assert re.search(r'viewBox="0 0 \d+ \d+"', svg)
    assert not re.search(r'<svg[^>]* (width|height)=', svg)


def test_invites_from_the_panel(monkeypatch):
    import time

    from deskpilot_agent import invites

    made = {}

    def fake_make(settings, minutes, apps=None, http=None):
        inv = invites.Invite(id="inv1", secret="s", expires=int(time.time()) + minutes * 60, apps=apps or {})
        invites.save([inv])
        made.update(minutes=minutes, apps=apps)
        return inv, "https://lapwing.test/app/join/inv1#s=x"

    monkeypatch.setattr(invites, "make", fake_make)
    monkeypatch.setattr(invites, "stop", lambda settings, inv_id, http=None: invites.save(
        [i for i in invites.load() if i.id != inv_id]))
    r = panel_api.invite_create({"minutes": 30, "apps": [{"key": "com.spotify.client", "name": "Spotify"}]})
    assert r["link"].endswith("#s=x") and made == {"minutes": 30, "apps": {"com.spotify.client": "Spotify"}}
    assert panel_api.invite_list({})["invites"][0]["apps"] == ["Spotify"]
    assert panel_api.invite_stop({"id": "inv1"})["invites"] == []
