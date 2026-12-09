import pytest


@pytest.fixture(autouse=True)
def isolated_audit_log(tmp_path, monkeypatch):
    """Never write test tool calls into the user's real ~/.deskpilot/audit.log."""
    monkeypatch.setattr("deskpilot_agent.approvals.AUDIT_LOG", tmp_path / "audit.log")


@pytest.fixture(autouse=True)
def isolated_policies(tmp_path, monkeypatch):
    """Permission rules in a temp file, with an in-memory keychain anchor (never the user's real ones)."""
    from deskpilot_agent import policy

    secrets: dict[str, str] = {}
    monkeypatch.setattr(policy, "POLICY_PATH", tmp_path / "policies.json")
    monkeypatch.setattr(policy, "PHONE_ONLINE", tmp_path / "phone_online")
    monkeypatch.setattr(policy, "get_secret", secrets.get)
    monkeypatch.setattr(policy, "set_secret", secrets.__setitem__)
    monkeypatch.setattr(policy, "_cache", None)
    monkeypatch.setattr(policy, "_screen", None)  # the live screen's cached view of every phone's rules
    monkeypatch.setattr(policy, "_denials", {})
    monkeypatch.setattr(policy, "_on_pause", [])
    monkeypatch.setattr(policy, "PAUSE_AFTER", 0)  # tests that pause set it themselves
    policy.use_phone(None)
    return secrets


@pytest.fixture(autouse=True)
def isolated_invites(tmp_path, monkeypatch):
    """Invites in a temp file (never the user's real ~/.deskpilot/invites.json)."""
    from deskpilot_agent import invites

    monkeypatch.setattr(invites, "PATH", tmp_path / "invites.json")
    monkeypatch.setattr(invites, "STOP_FILE", tmp_path / "guests.stop")
