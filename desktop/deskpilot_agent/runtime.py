"""Wires the control channel, agent, approvals and screen publisher together."""
from __future__ import annotations

import asyncio
import logging

from .agent.llm import build_router
from .agent.loop import Agent
from .approvals import ApprovalBroker
from .config import Settings, device_token
from .connection.secure import SecureLink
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
        # everything to/from the phone goes through the encrypted link once encryption is set up
        self.link = SecureLink(settings, self.channel.send)
        send = self.link.send
        self.approvals = ApprovalBroker(send, settings.approval_timeout_s)
        self.agent = Agent(settings, build_router(settings), default_registry(settings), send, self.approvals)
        self.screen = ScreenPublisher(settings.server_url, token, settings.stream_fps, settings.stream_max_width,
                                     settings.remote_control, keys=lambda: self.link.keys)
        self._bg: set[asyncio.Task] = set()
        self.link.on_keys_changed = self.screen.restart  # first phone approved: re-stream encrypted
        log.info("e2ee: %s", "on — only encrypted phone messages are accepted" if self.link.enabled
                 else "off — set it up from the phone")

    async def on_message(self, env: dict) -> None:
        env = await self.link.receive(env)  # decrypts, handles key setup, refuses plaintext when required
        if env is None:
            return
        t, p, sid = env["type"], env["payload"], env.get("session_id")
        send = self.link.send
        match t:
            case "chat.user":
                if self.agent.busy():
                    await send("error", {"code": "busy", "message": "Still working — stop it first."}, sid)
                    return
                self.agent.start(str(p.get("text", ""))[:4000], sid)
            case "agent.cancel":
                self.agent.cancel()
            case "approval.response":
                self.approvals.resolve(p, self.agent.tool_name_for(p.get("call_id", "")))
            case "stream.start":
                self._bg_task(self._wake_if_dark())  # don't delay the stream; waking takes ~2 s
                self.screen.start()
            case "stream.stop":
                self.screen.stop()
            case "voice.transcribe":
                self._bg_task(self._transcribe(p, sid))  # can take a few seconds; keep handling messages
            case "system.lock" | "system.wake" | "system.status":
                await self._system(t.split(".")[1], sid)
            case "ping":
                await send("pong", {}, sid)
            case _:
                log.debug("ignored %s", t)

    def _bg_task(self, coro) -> None:
        t = asyncio.create_task(coro)
        self._bg.add(t)
        t.add_done_callback(self._bg.discard)

    async def _wake_if_dark(self) -> None:
        """Someone opened the live view: if the display is off or the Mac is locked, turn the display on so
        they see the lock screen instead of black. Waking never unlocks anything."""
        from .tools import system

        try:
            if await asyncio.to_thread(system.display_asleep) or await asyncio.to_thread(system.is_locked):
                log.info("screen stream: display was off or locked; waking it for the viewer")
                await asyncio.to_thread(system.wake_display)
        except Exception:
            log.exception("auto-wake failed")

    async def _transcribe(self, p: dict, sid: str | None) -> None:
        """Voice clip from the phone → text for its message box (the user reviews it before sending)."""
        import base64
        import binascii

        from .voice import VoiceError, transcribe

        vid = p.get("id")
        try:
            audio = base64.b64decode(str(p.get("audio", "")), validate=True)
            text, engine = await transcribe(self.settings, audio, str(p.get("mime") or "audio/mp4"),
                                            str(p.get("context") or ""))
            log.info("voice: %d bytes transcribed by %s", len(audio), engine)
            await self.link.send("voice.text", {"id": vid, "text": text, "engine": engine}, sid)
        except (VoiceError, binascii.Error) as e:
            await self.link.send("voice.text", {"id": vid, "error": str(e)}, sid)
        except Exception as e:
            log.exception("voice: transcription failed")
            await self.link.send("voice.text", {"id": vid, "error": f"transcription failed ({type(e).__name__})"}, sid)

    async def _system(self, action: str, sid: str | None) -> None:
        """Lock/wake buttons on the phone: run directly (the phone already asked the user to confirm)."""
        from .approvals import audit
        from .tools import system

        if action == "lock":
            ok = await asyncio.to_thread(system.lock_screen)
            audit({"tool": "system.lock", "args": {}, "risk": "medium", "approved": True, "ok": ok, "summary": "phone"})
        elif action == "wake":
            await asyncio.to_thread(system.wake_display)
        locked = await asyncio.to_thread(system.is_locked)
        asleep = await asyncio.to_thread(system.display_asleep)
        await self.link.send("system.status", {"action": action, "locked": locked, "display_asleep": asleep}, sid)

    async def run(self) -> None:
        log.info("DeskPilot agent running (device %s)", self.settings.device_id)
        # warm the app/PATH index in the background so the first "open X" is instant
        self._warm = asyncio.create_task(asyncio.to_thread(_warm_discovery))
        await self.channel.run_forever()
