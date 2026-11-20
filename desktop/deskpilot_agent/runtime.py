"""Wires the control channel, agent, approvals and screen publisher together."""
from __future__ import annotations

import asyncio
import logging

from .agent.llm import build_router
from .agent.loop import Agent
from .approvals import ApprovalBroker
from .config import Settings, device_token
from .connection.ws_client import ControlChannel
from .stream.screen import ScreenPublisher
from .tools import default_registry

log = logging.getLogger(__name__)


def _warm_discovery() -> None:
    from .tools import discovery

    discovery.user_path()
    discovery.installed_apps()
    discovery.cli_tools()


class Runtime:
    def __init__(self, settings: Settings):
        token = device_token()
        if not token:
            raise SystemExit("Not paired. Run `deskpilot pair --code <code>` first.")
        self.settings = settings
        self.channel = ControlChannel(settings.server_url, token, self.on_message)
        self.approvals = ApprovalBroker(self.channel.send, settings.approval_timeout_s)
        self.agent = Agent(settings, build_router(settings), default_registry(settings),
                           self.channel.send, self.approvals)
        self.screen = ScreenPublisher(settings.server_url, token, settings.stream_fps, settings.stream_max_width,
                                     settings.remote_control)

    async def on_message(self, env: dict) -> None:
        t, p, sid = env["type"], env["payload"], env.get("session_id")
        match t:
            case "chat.user":
                if self.agent.busy():
                    await self.channel.send("error", {"code": "busy", "message": "Still working — stop it first."}, sid)
                    return
                self.agent.start(str(p.get("text", ""))[:4000], sid)
            case "agent.cancel":
                self.agent.cancel()
            case "approval.response":
                self.approvals.resolve(p, self.agent.tool_name_for(p.get("call_id", "")))
            case "stream.start":
                self.screen.start()
            case "stream.stop":
                self.screen.stop()
            case "ping":
                await self.channel.send("pong", {}, sid)
            case _:
                log.debug("ignored %s", t)

    async def run(self) -> None:
        log.info("DeskPilot agent running (device %s)", self.settings.device_id)
        # warm the app/PATH index in the background so the first "open X" is instant
        self._warm = asyncio.create_task(asyncio.to_thread(_warm_discovery))
        await self.channel.run_forever()
