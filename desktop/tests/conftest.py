import pytest


@pytest.fixture(autouse=True)
def isolated_audit_log(tmp_path, monkeypatch):
    """Never write test tool calls into the user's real ~/.deskpilot/audit.log."""
    monkeypatch.setattr("deskpilot_agent.approvals.AUDIT_LOG", tmp_path / "audit.log")
