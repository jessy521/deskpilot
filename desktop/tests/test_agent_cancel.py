import asyncio

import pytest

from deskpilot_agent.agent.loop import Agent
from deskpilot_agent.approvals import ApprovalBroker
from deskpilot_agent.config import Settings
from deskpilot_agent.tools import default_registry


@pytest.mark.asyncio
async def test_cancel_during_approval_leaves_valid_history():
    sent: list[tuple[str, dict]] = []

    async def send(type_, payload=None, session_id=None):
        sent.append((type_, payload))

    settings = Settings()
    agent = Agent(settings, router=None, tools=default_registry(settings), send=send,
                  approvals=ApprovalBroker(send, timeout_s=30))

    async def fake_turn(_sid):
        call = {"id": "c1", "type": "function",
                "function": {"name": "run_shell", "arguments": '{"command": "uptime && date"}'}}
        return {"role": "assistant", "content": None, "tool_calls": [call]}, "fake"

    agent._llm_turn = fake_turn
    agent.start("run it", None)
    for _ in range(50):  # wait until the agent is blocked on the approval
        if any(t == "approval.request" for t, _ in sent):
            break
        await asyncio.sleep(0.01)
    agent.cancel()
    await asyncio.sleep(0.05)

    assert not agent.busy()
    tool_msgs = [m for m in agent.history if m["role"] == "tool"]
    assert [m["tool_call_id"] for m in tool_msgs] == ["c1"]
    assert ("chat.agent.done", {"text": "Stopped.", "model": "fake"}) in sent
