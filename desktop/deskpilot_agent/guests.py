"""The running agent's side of invites (see invites.py): a guest introduces itself, the person here lets it in or
not, and the guest's session ends with the invite (Stop, the time limit, or the guest leaving).

While let in, a guest is a temporary paired client (e2ee.Phone kind "guest") so the existing machinery protects it
and from it: its own keys, its rules (invites.rules: apps visible, only the invite's apps usable, no folders, no
agent), the screen's blacking out of hidden apps, and take-over checks. Its rules are written before it's added,
and set to lockdown (not just removed) when it ends, so a stale key can never act with default access.
"""
from __future__ import annotations

import asyncio
import hmac
import logging
import time
from collections.abc import Awaitable, Callable

from . import admit, e2ee, invites, policy
from .config import Settings

log = logging.getLogger(__name__)

# what a guest may ask for: watching and leaving; take-over input goes through LiveKit (stream/screen.py)
GUEST_ALLOWED = {"stream.start", "stream.stop"}
WATCH_EVERY_S = 2


class Guests:
    def __init__(self, settings: Settings, send: Callable[..., Awaitable[None]],
                 raw_send: Callable[..., Awaitable[None]], phones: Callable[[], dict[str, e2ee.Phone]],
                 reload_keys: Callable[[], None], on_screen_change: Callable[[], None],
                 notify: Callable[[str, str], None]):
        self.settings = settings
        self.send = send                  # sealed for one client (SecureLink.send)
        self.raw_send = raw_send          # unencrypted envelope to the server (e2ee.reject, guest.close)
        self.phones = phones              # the clients the agent knows now (SecureLink.phones)
        self.reload_keys = reload_keys    # the SecureLink's (and the screen process's) known clients changed
        self.on_screen_change = on_screen_change  # a guest left: new video key so it can't keep watching
        self.notify = notify
        self._asking: set[str] = set()

    # ---- a guest knocks ----
    async def on_join(self, payload: dict) -> None:
        inv_id = str(payload.get("invite", ""))
        inv = invites.get(inv_id)
        name = admit._clean(str(payload.get("name", "")))
        try:
            guest_pub = e2ee.b64d(str(payload.get("pub", "")))
            mac = e2ee.b64d(str(payload.get("mac", "")))
        except ValueError:
            guest_pub, mac = b"", b""
        pid = e2ee.phone_id(guest_pub) if len(guest_pub) == 32 else ""
        if inv is None or inv.expired or len(guest_pub) != 32:
            await self._refuse(inv_id, pid, "This invite has ended.")
            return
        identity = e2ee.load_identity()
        secret = e2ee.b64ud(inv.secret)
        if not hmac.compare_digest(mac, invites.join_mac(secret, inv.id, e2ee.raw_pub(identity), guest_pub)):
            # only something that saw the link can make this MAC: anything else is refused without asking
            log.warning("invites: a join for %s with a wrong proof was refused", inv.id)
            await self._refuse(inv_id, pid, "This link isn't valid.")
            return
        if inv.guest and inv.guest != pid:
            await self._refuse(inv_id, pid, "Someone else is already using this invite.")
            return
        if inv.guest == pid and pid in e2ee.load_phones():  # the same guest reconnecting: already let in
            await self._welcome(inv, pid)
            return
        if inv_id in self._asking:
            return
        self._asking.add(inv_id)
        try:
            log.info("invites: %s asks to join (%s)", name, inv.id)
            ok = await asyncio.to_thread(admit.ask, name, list(inv.apps.values()))
        finally:
            self._asking.discard(inv_id)
        inv = invites.get(inv_id)  # it may have been stopped while the question was up
        if not ok or inv is None or inv.expired:
            await self._refuse(inv_id, pid, f"{self.settings_name()} didn\u2019t let you in.")
            return
        key = invites.guest_key(identity, secret, inv.id, guest_pub)
        # rules first, so the guest never exists without them (no rules would mean full access)
        policy.change(pid, invites.rules(inv), confirm=lambda _why: True)
        phones = e2ee.load_phones()
        phones[pid] = e2ee.Phone(id=pid, name=f"{name} (guest)", pub=e2ee.b64e(guest_pub), key=e2ee.b64e(key),
                                 added=int(time.time()), kind="guest", invite=inv.id, expires=inv.expires)
        e2ee.save_phones(phones)
        inv.guest, inv.guest_name = pid, name
        invites.update(inv)
        self.reload_keys()
        log.info("guest watching: %s", name)  # the menu bar / tray show "<name> is watching · Stop"
        self.notify(f"{name} is watching your screen", "Stop it any time from the Lapwing menu.")
        await self._welcome(inv, pid)

    async def _welcome(self, inv: invites.Invite, pid: str) -> None:
        # let in: the guest may now start the stream; it's told how long and whether it may control (sealed)
        await self.send("guest.admitted", {"expires": inv.expires, "control": bool(inv.apps),
                                           "apps": sorted(inv.apps.values())}, None, to=[pid])

    async def _refuse(self, inv_id: str, pid: str, reason: str) -> None:
        await self.raw_send("e2ee.reject", {"to": pid, "invite": inv_id, "reason": reason})
        await self.raw_send("guest.close", {"invite": inv_id})

    def settings_name(self) -> str:
        from .pair import laptop_name

        return laptop_name()

    # ---- ending ----
    async def end(self, inv_id: str, why: str) -> None:
        """The invite is over: forget its guest (lockdown rules first), end its connection and the server's copy."""
        inv = invites.get(inv_id)
        phones = e2ee.load_phones()
        gone = [pid for pid, ph in phones.items() if ph.kind == "guest" and ph.invite == inv_id]
        for pid in gone:
            policy.change(pid, policy.LOCKDOWN, confirm=lambda _why: True)  # tightening: never asks
            del phones[pid]
        if gone:
            e2ee.save_phones(phones)
            self.reload_keys()
            self.on_screen_change()
            name = (inv.guest_name if inv else "") or "The guest"
            log.info("guest left: %s (%s)", name, why)
        if inv is not None:
            await asyncio.to_thread(invites.stop, self.settings, inv_id)
        await self.raw_send("guest.close", {"invite": inv_id})

    async def on_left(self, payload: dict) -> None:
        """The guest's connection closed (it left, or lost its network): the session is over."""
        inv = invites.get(str(payload.get("invite", "")))
        if inv is not None and inv.guest:
            await self.end(inv.id, "left")

    async def watch(self) -> None:
        """Every few seconds: invites past their time end; Stop in the menu bar ends all; an invite removed in the
        panel (or by `lapwing invite --stop`) ends its guest; guests whose invite is gone are forgotten."""
        while True:
            await asyncio.sleep(WATCH_EVERY_S)
            try:
                await self._tick()
            except Exception:
                log.exception("invites: check failed")

    async def _tick(self) -> None:
        if invites.STOP_FILE.exists():
            invites.STOP_FILE.unlink(missing_ok=True)
            for inv in invites.load():
                await self.end(inv.id, "stopped at the computer")
        live = {i.id: i for i in invites.load()}
        for inv in live.values():
            if inv.expired:
                await self.end(inv.id, "time is up")
        for ph in list(e2ee.load_phones().values()):
            if ph.kind == "guest" and (ph.invite not in live or ph.expires <= time.time()):
                await self.end(ph.invite, "invite ended")

    def is_guest(self, pid: str | None) -> bool:
        ph = self.phones().get(pid or "")
        return bool(ph and ph.kind == "guest")
