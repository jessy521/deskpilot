"""Wires the control channel, agent, approvals and screen publisher together."""
from __future__ import annotations

import asyncio
import logging

from . import policy
from .agent.llm import build_router
from .agent.loop import Agent
from .approvals import ApprovalBroker
from .browse import FileBrowser
from .clipboard import ClipboardSync
from .config import Settings, device_token
from .connection.journal import Journal
from .connection.secure import SecureLink
from .connection.ws_client import ControlChannel, Removed
from .mcp_bridge import MCPManager
from .sleepwatch import SleepWatch
from .stream.process import ScreenProcess
from .tools import default_registry
from .tools.files import SendFileToPhone
from .transfer import FileTransfers

log = logging.getLogger(__name__)


def _warm_discovery() -> None:
    from .tools import discovery

    discovery.user_path()
    discovery.installed_apps()
    discovery.cli_tools()


# What a paused phone may not do (it may still connect, catch up and see its rules)
PAUSED_REFUSES = {"chat.user", "stream.start", "clipboard.set", "clipboard.get", "voice.transcribe",
                  "fs.places", "fs.list", "fs.get", "fs.mkdir", "fs.rename", "fs.trash",
                  "system.lock", "system.wake", "approval.response", "curtain.set", "models.set"}
PAUSED_MESSAGE = ("This phone is paused by the permission rules on the computer after repeated blocked actions. "
                  "Someone at the computer can resume it in Lapwing → Permissions.")


def notify_computer(title: str, text: str) -> None:
    """A notification on the computer itself (for whoever sits there): macOS Notification Center, or a Windows
    balloon from the notification area."""
    import subprocess

    from .osinfo import IS_MAC, IS_WINDOWS

    try:
        if IS_MAC:
            q = lambda v: '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'  # noqa: E731
            subprocess.run(["osascript", "-e", f"display notification {q(text)} with title {q(title)}"],
                           timeout=10, capture_output=True)
        elif IS_WINDOWS:
            from . import win

            sq = lambda v: "'" + v.replace("'", "''") + "'"  # noqa: E731
            win.powershell(
                "Add-Type -AssemblyName System.Windows.Forms; $n = New-Object System.Windows.Forms.NotifyIcon; "
                "$n.Icon = [System.Drawing.SystemIcons]::Shield; $n.Visible = $true; "
                f"$n.ShowBalloonTip(10000, {sq(title)}, {sq(text)}, 'Warning'); Start-Sleep 10; $n.Dispose()",
                timeout=20)
    except Exception:
        log.exception("couldn't show a notification on the computer")


class Runtime:
    def __init__(self, settings: Settings):
        token = device_token()
        if not token or not settings.device_id:
            raise SystemExit("Not paired. Run `lapwing pair` and scan the QR code with the Lapwing app.")
        self.settings = settings
        self.channel = ControlChannel(settings.server_url, token, self.on_message)
        # everything to/from phones is end-to-end encrypted, one key per paired phone
        self.link = SecureLink(settings, self.channel.send)
        self.sleep = SleepWatch(self.channel)  # "asleep" status and waking from the phone
        # numbers and keeps the messages a phone must not miss, to replay after it reconnects
        self.journal = Journal(self.link.send, lambda: self.approvals.pending_requests())
        send = self.journal.send
        self.clipboard = ClipboardSync(self.link.send, settings.clipboard_sync)
        # files both ways; the agent can send files to the phone; uploads into a folder the file browser shows
        self.transfers = FileTransfers(self.link.send, settings=settings)
        self.browser = FileBrowser(settings, self.link.send, self.transfers)  # fs.*: folders, straight from disk
        self._bg: set[asyncio.Task] = set()
        self._phones_online = -1
        self.approvals = ApprovalBroker(send, settings.approval_timeout_s)
        tools = default_registry(settings)
        tools.add(SendFileToPhone(settings, self.transfers))
        self.agent = Agent(settings, build_router(settings), tools, send, self.approvals)
        self.mcp = MCPManager(settings, tools)  # tools from the user's MCP servers join the registry once connected
        # The live screen runs in its own process, so a crash in capture/LiveKit/input can't stop chat.
        self.screen = ScreenProcess(
            # each streaming session gets a new video key; every paired client receives it encrypted
            on_media_key=lambda key: self._bg_task(self._send_media_key(key)),
            on_failed=lambda msg: self._bg_task(self.journal.send("error", {"code": "screen", "message": msg})),
            on_denied=lambda phone, app: policy.note_denial(phone, f"take-over in {app}"))
        self._policy_sent: dict[str, dict] = {}  # the policy.state each phone was last sent
        # privacy curtain: the computer's monitor black and its keyboard/mouse blocked while used from here
        from .curtain import Curtain, default_host

        self.curtain = Curtain(self.link.send, lambda: self.screen.running, default_host())
        # invites: guests knock, are let in (or not) at the computer, and leave with the invite (guests.py)
        from .guests import Guests

        self.guests = Guests(settings, self.link.send, self.channel.send, lambda: self.link.phones,
                             reload_keys=self._reload_keys, on_screen_change=self.screen.restart,
                             notify=notify_computer)
        self._loop: asyncio.AbstractEventLoop | None = None
        policy.on_pause(self._paused_from_anywhere)
        log.info("paired phones: %s", ", ".join(p.name for p in self.link.phones.values()) or "none yet")

    async def on_message(self, env: dict) -> None:
        if env.get("type") == "phones.online":  # from the backend: how many phone apps are open (no content)
            self._presence(int((env.get("payload") or {}).get("count", 0)))
            return
        if env.get("type") == "wake":  # from the backend: a phone asked to wake this computer (no content)
            await self.sleep.wake()
            return
        if env.get("type") == "guest.join":  # someone opened an invite link: ask the person here (guests.py)
            self._bg_task(self.guests.on_join(env.get("payload") or {}))
            return
        if env.get("type") == "guest.left":  # from the backend: a guest's connection closed
            self._bg_task(self.guests.on_left(env.get("payload") or {}))
            return
        env = await self.link.receive(env)  # decrypts; drops anything not from a paired phone
        if env is None:
            return
        t, p, sid, phone = env["type"], env["payload"], env.get("session_id"), env.get("phone")
        from .guests import GUEST_ALLOWED

        guests = getattr(self, "guests", None)  # (tests build a bare Runtime)
        if guests is not None and guests.is_guest(phone) and t not in GUEST_ALLOWED and t != "ping":
            log.info("invites: a guest's %s was refused (guests may only watch)", t)
            return
        send = self.link.send
        if t in PAUSED_REFUSES and phone and (await asyncio.to_thread(policy.for_phone, phone)).paused:
            await send("error", {"code": "paused", "message": PAUSED_MESSAGE}, sid, to=[phone])
            return
        match t:
            case t if t.startswith("file."):
                if phone:
                    await self.transfers.handle(t, p, sid, phone)
            case t if t.startswith("fs."):
                if phone:
                    self._bg_task(self.browser.handle(t, p, sid, phone))  # a download takes a while
            case "browser.add":  # the phone vouches for a browser it scanned (pair.add_browser)
                if phone:
                    self._bg_task(self._add_browser(p, sid, phone))
            case "clipboard.set" | "clipboard.get":
                if phone:
                    await self.clipboard.handle(t, p, sid, phone)
            case "session.sync":  # a phone (re)connected: replay what it missed, then the current state
                if phone:
                    after = p.get("after")
                    n = await self.journal.sync(after if isinstance(after, int) else None, phone)
                    if n:
                        log.info("caught a phone up on %d message(s) it missed", n)
                    self._policy_sent.pop(phone, None)
                    await self._send_policy(phone)  # its rules, so it shows only what it may do
                    await send("curtain.state", self.curtain.state(), None, to=[phone])
                    await self._send_models(phone)
            case "chat.user":
                text = str(p.get("text", ""))[:4000]
                if self.agent.busy():
                    self.agent.steer(text)  # joins the running task at its next step
                    return
                self.agent.start(text, sid, phone)
            case "agent.cancel":
                self.agent.cancel()
            case "approval.response":
                self.approvals.resolve(p, self.agent.tool_name_for(p.get("call_id", "")))
            case "stream.start":
                self._bg_task(self._wake_if_dark())  # don't delay the stream; waking takes ~2 s
                running = self.screen.running
                self.screen.start()
                if running and self.screen.media_key and phone:  # joining a stream already in progress
                    await send("stream.key", {"key": self.screen.media_key}, sid, to=[phone])
            case "stream.stop":
                self.screen.stop()
            case "curtain.set":
                pol = await asyncio.to_thread(policy.for_phone, phone)
                await self.curtain.request(bool(p.get("on")), phone, sid,
                                           allowed=bool(phone) and pol.full_access and not pol.paused)
            case "voice.transcribe":
                self._bg_task(self._transcribe(p, sid, phone))  # takes a few seconds; keep handling messages
            case "system.lock" | "system.wake" | "system.status":
                await self._system(t.split(".")[1], sid)
            case "models.get":
                if phone:
                    await self._send_models(phone)
            case "models.set":  # the phone picks the main model among those with a key here
                if phone:
                    await self._set_model(str(p.get("model", "")), phone)
            case "ping":
                await send("pong", {}, sid)
            case _:
                log.debug("ignored %s", t)

    # ---- the AI model (agent/models.py) ----
    async def _send_models(self, phone: str) -> None:
        from .agent import models

        view = await asyncio.to_thread(models.state, self.settings)
        await self.link.send("models.state", view, None, to=[phone])

    async def _set_model(self, model: str, phone: str) -> None:
        from .agent import models
        from .agent.llm import build_router

        if self.agent.busy():
            await self.link.send("models.state", {**(await asyncio.to_thread(models.state, self.settings)),
                                                  "message": "Wait for the current task to finish, then switch."},
                                 None, to=[phone])
            return
        try:
            saved = await asyncio.to_thread(models.set_main, model)
            self.settings.providers = saved.providers
            self.agent.router = await asyncio.to_thread(build_router, self.settings)
        except (ValueError, RuntimeError) as e:
            await self.link.send("models.state", {**(await asyncio.to_thread(models.state, self.settings)),
                                                  "message": str(e)}, None, to=[phone])
            return
        view = await asyncio.to_thread(models.state, self.settings)
        log.info("main model set from a phone: %s", (view.get("main") or {}).get("label"))
        from .approvals import audit

        audit({"tool": "models.set", "args": {"model": model}, "approved": True, "ok": True, "phone": phone})
        for ph in list(self.link.phones):  # every paired phone shows the same main model
            await self.link.send("models.state", {**view, "message": f"Now using {view['main']['label']}"}
                                 if ph == phone and view.get("main") else view, None, to=[ph])

    # ---- permission rules (policy.py) ----
    async def _send_policy(self, phone: str) -> None:
        """policy.state to the phone, if it changed since it was last sent."""
        view = await asyncio.to_thread(policy.phone_view, phone, self.settings.remote_control)
        if self._policy_sent.get(phone) != view:
            self._policy_sent[phone] = view
            await self.link.send("policy.state", view, None, to=[phone])

    async def _send_media_key(self, key: str) -> None:
        """A new video key: to every phone and browser, and to each guest separately (guests never get
        everyone's messages)."""
        await self.link.send("stream.key", {"key": key})
        guests = [pid for pid, ph in self.link.phones.items() if ph.kind == "guest"]
        if guests:
            await self.link.send("stream.key", {"key": key}, None, to=guests)

    def _reload_keys(self) -> None:
        """The paired clients changed (a guest came or went): here and in the screen process."""
        self.link.reload()
        self.screen.reload_keys()

    async def _watch_policies(self) -> None:
        """Rules changed in the panel or by `lapwing policy` reach the phones within a few seconds."""
        while True:
            await asyncio.sleep(2)
            for pid in list(self.link.phones):
                try:
                    await self._send_policy(pid)
                except Exception:
                    log.exception("policy: couldn't send a phone its rules")

    def _paused_from_anywhere(self, phone: str, reason: str) -> None:
        """policy.pause may run on a tool's thread: continue on the event loop."""
        if self._loop is not None:
            self._loop.call_soon_threadsafe(lambda: self._bg_task(self._paused(phone, reason)))

    async def _paused(self, phone: str, reason: str) -> None:
        name = getattr(self.link.phones.get(phone), "name", "") or "A phone"
        if self.agent.busy():
            self.agent.cancel()
        await self.link.send("error", {"code": "paused", "message": PAUSED_MESSAGE}, None, to=[phone])
        await self._send_policy(phone)
        await asyncio.to_thread(notify_computer, f"{name} was paused",
                                f"{reason}. Open Lapwing → Permissions to resume it.")

    def _presence(self, count: int) -> None:
        """Logs which phone has the app open; the menu bar shows it (see macos/main.swift)."""
        self.link.reload()  # pairing may have replaced the phone since startup
        if not self.link.phones:  # an unpaired phone's app being open isn't "connected": it's refused
            self._phones_online = -1
            from . import policy

            policy.mark_phone_online(False)
            return
        name = next(iter(self.link.phones.values())).name
        if count != self._phones_online:
            self._phones_online = count
            from . import policy

            policy.mark_phone_online(count > 0)  # loosening rules then needs Touch ID, not a click
            log.info("phone connected: %s" if count else "phone disconnected: %s", name)

    async def _add_browser(self, p: dict, sid: str | None, phone: str) -> None:
        from .pair import PairingError, add_browser

        try:
            res = await add_browser(self.settings, phone, p)
        except PairingError as e:
            log.info("browser not added for %s: %s", phone[:8], e)
            await self.link.send("browser.refused", {"request": p.get("request"), "error": str(e)}, sid, to=[phone])
            return
        self.link.reload()  # it can connect straight away
        if not res.get("already"):
            who = getattr(self.link.phones.get(phone), "name", "Your phone")
            self._bg_task(asyncio.to_thread(
                notify_computer, f"{who} added a browser: {res['name']}",
                "It has the same access as the phone. Remove it any time in Lapwing → Devices."))
        await self.link.send("browser.added", {"request": p.get("request"), **res}, sid, to=[phone])

    def _bg_task(self, coro) -> None:
        t = asyncio.create_task(coro)
        self._bg.add(t)
        t.add_done_callback(self._bg_done)

    def _bg_done(self, t: asyncio.Task) -> None:
        self._bg.discard(t)
        if not t.cancelled() and (e := t.exception()) is not None:
            log.error("background task failed: %r", e, exc_info=e)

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

    async def _transcribe(self, p: dict, sid: str | None, phone: str | None = None) -> None:
        """Voice clip from the phone → text for its message box (the user reviews it before sending)."""
        import base64
        import binascii

        from .voice import VoiceError, transcribe

        vid = p.get("id")
        to = [phone] if phone else None  # only the phone that asked
        try:
            audio = base64.b64decode(str(p.get("audio", "")), validate=True)
            text, engine = await transcribe(self.settings, audio, str(p.get("mime") or "audio/mp4"),
                                            str(p.get("context") or ""))
            log.info("voice: %d bytes transcribed by %s", len(audio), engine)
            await self.link.send("voice.text", {"id": vid, "text": text, "engine": engine}, sid, to=to)
        except (VoiceError, binascii.Error) as e:
            await self.link.send("voice.text", {"id": vid, "error": str(e)}, sid, to=to)
        except Exception as e:
            log.exception("voice: transcription failed")
            await self.link.send("voice.text", {"id": vid, "error": f"transcription failed ({type(e).__name__})"}, sid,
                                 to=to)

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
        log.info("Lapwing agent running (device %s)", self.settings.device_id)
        try:
            from .agent.models import ADD_KEY_HINT, has_cloud_model

            if not has_cloud_model(self.settings):  # the menu bar app opens the panel's models page on this line
                log.warning("no AI model is set up: chat won't work until a key is added. %s", ADD_KEY_HINT)
        except Exception:
            log.debug("couldn't check the AI keys", exc_info=True)
        from .osinfo import IS_WINDOWS

        if IS_WINDOWS:
            from . import win

            win.dpi_aware()  # before any capture or pointer work
            win.keep_awake(True)  # like "Keep Mac awake": idle sleep would cut the phone off
        # warm the app/PATH index in the background so the first "open X" is instant
        self._warm = asyncio.create_task(asyncio.to_thread(_warm_discovery))
        self.mcp.start()
        self._loop = asyncio.get_running_loop()
        self._bg_task(self._watch_policies())
        self._bg_task(self.guests.watch())
        self._bg_task(self.curtain.watch())
        self.sleep.install(asyncio.get_running_loop())
        try:
            await self.channel.run_forever()
        except Removed:
            # removed on the phone (or the account was deleted): this pairing is useless now
            from .pair import forget_pairing

            forget_pairing(self.settings)
            raise SystemExit("Not paired: this laptop was removed from your account on the phone. "
                             "Choose Pair a phone to pair again.") from None
        finally:
            from . import policy

            policy.mark_phone_online(False)
            if self.curtain.on:  # never leave a curtained computer unlocked behind us
                try:
                    await self.curtain.lift("agent")
                except Exception:
                    log.exception("privacy curtain: couldn't lift it on the way out")
            await self.mcp.stop()
            await self.screen.close()
