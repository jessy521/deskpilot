"""The Windows tray app: status from the agent's log lines, and the agent supervisor."""
from __future__ import annotations

import sys
import textwrap
import time

import pytest

from deskpilot_agent import tray


def test_status_follows_the_agent_log():
    s = tray.Status()
    lines = [
        "INFO deskpilot_agent.runtime: paired phones: iPhone",
        "INFO deskpilot_agent.connection.ws_client: connected to wss://x/ws/device",
        "INFO deskpilot_agent.runtime: phone connected: iPhone",
        "INFO deskpilot_agent.stream.screen: screen stream: connected to LiveKit room r (end-to-end encrypted)",
    ]
    for line in lines:
        assert s.parse(line)
    assert (s.phone, s.connected, s.phone_open, s.streaming, s.state) == ("iPhone", True, True, True, "Connected")
    assert s.color == "live"
    assert s.parse("INFO deskpilot_agent.stream.screen: screen stream: stopped")
    assert s.color == "ok"
    assert not s.parse("DEBUG something unrelated")
    assert s.parse("WARNING deskpilot_agent.connection.ws_client: connection lost: boom")
    assert s.state == "Reconnecting…" and not s.connected and s.color == "busy"


def test_status_first_run_needs():
    s = tray.Status()
    s.parse("Not paired. Run `lapwing pair` and scan the QR code with the Lapwing app.")
    assert s.needs_pairing and not s.removed and s.color == "off"
    s = tray.Status()
    s.parse("Not paired: this laptop was removed from your account on the phone.")
    assert s.removed and "Removed" in s.state
    s = tray.Status()
    s.parse("RuntimeError: No usable LLM provider. Run `lapwing setup` first.")
    assert s.needs_keys and "AI keys" in s.state


def test_status_shows_guests_red():
    s = tray.Status()
    s.parse("x ws_client: connected to wss://example")
    assert s.parse("INFO deskpilot_agent.guests: guest watching: Ankit")
    assert s.guests == ["Ankit"] and s.color == "guest"
    assert not s.parse("INFO deskpilot_agent.guests: guest watching: Ankit")  # once
    assert s.parse("INFO deskpilot_agent.guests: guest left: Ankit (stopped here)")
    assert s.guests == [] and s.color == "ok"


def test_stop_guests_writes_the_stop_file(tmp_path, monkeypatch):
    from deskpilot_agent import invites

    monkeypatch.setattr(invites, "STOP_FILE", tmp_path / "guests.stop")
    tray.stop_guests()
    assert (tmp_path / "guests.stop").exists()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows process flags")
def test_agent_process_logs_and_restarts(tmp_path, monkeypatch):
    monkeypatch.setattr(tray, "LOG", tmp_path / "agent.log")
    script = tmp_path / "fake_agent.py"
    script.write_text(textwrap.dedent("""
        import sys
        print("x deskpilot_agent.runtime: paired phones: Pixel")
        print("x ws_client: connected to wss://example")
        sys.exit(3)
    """))
    status, changes = tray.Status(), []
    agent = tray.AgentProcess(status, lambda: changes.append(status.state), cli=[sys.executable, str(script)])
    agent.delay = 0.2
    agent.start()
    deadline = time.monotonic() + 15
    while sum("Stopped (exit 3)" in c for c in changes) < 2 and time.monotonic() < deadline:
        time.sleep(0.05)  # it stops, waits, starts again, stops again
    agent.quitting = True
    agent.stop()
    assert status.phone == "Pixel"
    assert sum("Stopped (exit 3)" in c for c in changes) >= 2
    assert "paired phones: Pixel" in (tmp_path / "agent.log").read_text()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows process flags")
def test_agent_process_waits_for_pairing(tmp_path, monkeypatch):
    monkeypatch.setattr(tray, "LOG", tmp_path / "agent.log")
    script = tmp_path / "unpaired.py"
    script.write_text("import sys\nsys.exit('Not paired. Run `lapwing pair`.')\n")
    status = tray.Status()
    agent = tray.AgentProcess(status, lambda: None, cli=[sys.executable, str(script)])
    agent.delay = 0.1
    agent.start()
    time.sleep(2)
    assert status.needs_pairing and not agent.running  # not restarted in a loop: it waits for pairing


def test_installed_app_defaults_to_the_public_server(monkeypatch):
    from deskpilot_agent import config

    assert config.Settings().server_url == "http://localhost:8080"  # source checkout: local backend
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert config.Settings().server_url == config.PUBLIC_SERVER
    assert config.Settings(server_url="https://mine.example").server_url == "https://mine.example"


@pytest.mark.skipif(sys.platform != "win32", reason="pystray's Windows backend")
def test_left_click_opens_the_menu(monkeypatch):
    import pystray
    from pystray._util import win32

    seen = []
    monkeypatch.setattr(pystray.Icon, "_on_notify", lambda self, wparam, lparam: seen.append(lparam))
    icon_cls = tray.tray_icon_class()
    icon_cls._on_notify(object.__new__(icon_cls), 0, win32.WM_LBUTTONUP)
    assert seen == [win32.WM_RBUTTONUP]
