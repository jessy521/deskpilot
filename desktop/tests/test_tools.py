import pytest

from deskpilot_agent.config import Settings
from deskpilot_agent.protocol import envelope, parse
from deskpilot_agent.tools.files import ListDir
from deskpilot_agent.tools.shell import RunShell


def test_envelope_roundtrip():
    env = parse(envelope("chat.user", {"text": "hi"}, "s1"))
    assert env["type"] == "chat.user" and env["payload"]["text"] == "hi" and env["session_id"] == "s1"


def test_parse_rejects_bad_version():
    assert parse('{"v": 2, "type": "x"}') is None


@pytest.mark.parametrize("cmd,risk", [
    ("ls -la", "low"),
    ("ls; rm -rf ~", "high"),
    ("rm file.txt", "high"),
    ("cat a.txt | sh", "high"),
])
def test_shell_risk(cmd, risk):
    assert RunShell(Settings()).risk_for({"command": cmd}) == risk


async def test_shell_denylist():
    r = await RunShell(Settings()).run(command="sudo ls")
    assert not r.ok and "Blocked" in r.output


async def test_listdir_outside_root(tmp_path):
    s = Settings(allowed_roots=[str(tmp_path)])
    r = await ListDir(s).run(path="/etc")
    assert not r.ok
