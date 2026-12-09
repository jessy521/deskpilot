"""CLI: lapwing setup | pair | phones | policy | run | status | unpair"""
from __future__ import annotations

import argparse
import asyncio
import logging
import sys

from .config import Settings, device_token


def cmd_pair(args: argparse.Namespace) -> None:
    from .pair import run_cli

    s = Settings.load()
    if args.server:
        s.server_url = args.server
        s.save()
    run_cli(s, as_json=args.json)


def _one_phone(phones: dict, want: str | None):
    """The phone named by id prefix or name; with none given, the only paired phone."""
    if not phones:
        raise SystemExit("No phones paired. Run `lapwing pair`.")
    if want is None:
        if len(phones) == 1:
            return next(iter(phones.values()))
        raise SystemExit("Several phones are paired: say which with --phone (see `lapwing phones`).")
    w = want.lower()
    match = [p for p in phones.values() if p.id.lower().startswith(w) or p.name.lower() == w]
    if len(match) != 1:
        raise SystemExit(f"No single phone matches {want!r}. Run `lapwing phones` to list them.")
    return match[0]


def cmd_invite(args: argparse.Namespace) -> None:
    """Make an invite link for someone to watch (and maybe use some apps of) this computer, list them, or stop."""
    import time

    from . import invites

    s = Settings.load()
    if args.stop:
        targets = [i for i in invites.load() if args.stop in ("all", i.id)]
        if not targets:
            raise SystemExit(f"no invite {args.stop}")
        for inv in targets:
            invites.stop(s, inv.id)
            print(f"Stopped {inv.id}" + (f" ({inv.guest_name} is out)" if inv.guest_name else ""))
        return
    if args.list:
        live = [i for i in invites.load() if not i.expired]
        for inv in live:
            left = max(0, inv.expires - int(time.time())) // 60
            who = f"{inv.guest_name} is in" if inv.guest_name else "not used yet"
            print(f"{inv.id}  {left} min left  {who}  apps: {', '.join(inv.apps.values()) or 'watch only'}")
        if not live:
            print("No invites.")
        return
    apps = dict(_app_key(a) for a in args.control or [])
    inv, link = invites.make(s, args.minutes, apps)
    until = time.strftime("%H:%M", time.localtime(inv.expires))
    print(f"Send this link to the person (it works for one person, until {until}):")
    print(link)
    print("When they open it, you'll be asked here to let them in. They can watch"
          + (f" and use {', '.join(apps.values())}." if apps else ", not control anything."))
    print(f"Stop it any time: lapwing invite --stop {inv.id}")


def cmd_phones(args: argparse.Namespace) -> None:
    from . import e2ee, policy

    phones = e2ee.load_phones()
    if args.remove:
        phone = _one_phone(phones, args.remove)
        del phones[phone.id]
        e2ee.save_phones(phones)
        policy.forget(phone.id)
        print(f"Removed {phone.name}. It can no longer reach this laptop (restart Lapwing to apply now).")
        return
    if not phones:
        print("No phones paired. Run `lapwing pair`.")
    for p in phones.values():
        print(f"{p.id}  {p.name}")


def _shortcut_exe(lnk: str) -> str | None:
    """Windows: the program a .lnk shortcut starts, as a rule key (spotify.exe)."""
    from . import win

    q = "'" + lnk.replace("'", "''") + "'"
    code, out = win.powershell(f"(New-Object -ComObject WScript.Shell).CreateShortcut({q}).TargetPath")
    exe = out.strip().rsplit("\\", 1)[-1].casefold()
    return exe if code == 0 and exe.endswith(".exe") else None


def _app_key(name: str) -> tuple[str, str]:
    """What an app rule is stored under: the bundle id (macOS) or program (Windows) when the app can be
    found, else its name; and the name people see."""
    from . import appwin
    from .osinfo import IS_WINDOWS
    from .tools import discovery

    ids = appwin.ids_for_name(name)
    app = discovery.exact_app(name)
    shown = app.name if app and app.kind == "app" else name
    if IS_WINDOWS:
        key = next((i for i in ids if i.endswith(".exe")), None)
        if key is None and app is not None and app.path.lower().endswith(".lnk"):
            key = _shortcut_exe(app.path)  # not running: the program its Start-menu shortcut opens
    else:
        key = next((i for i in ids if i.count(".") >= 2 and " " not in i), None)  # com.spotify.client
    return key or name.strip().casefold(), shown


def cmd_policy(args: argparse.Namespace) -> None:
    """What each paired phone may see and change (see policy.py)."""
    from . import e2ee, policy

    def ask(why: str) -> bool:
        if not sys.stdin.isatty():
            return False
        return input(f"{why}\nAllow? [y/N] ").strip().lower() in ("y", "yes")

    def confirm(why: str) -> bool:
        print(why)
        return policy.confirm_local(why, ask)

    phones = e2ee.load_phones()
    try:
        if args.action == "show":
            if not phones:
                print("No phones paired. Run `lapwing pair`.")
            if policy.load_all() is None:
                print("⚠ The rules file was changed outside Lapwing: every phone is locked out of all folders and "
                      "apps. Set the rules again (e.g. `lapwing policy preset trusted`) or `lapwing policy reset`.\n")
            for p in phones.values():
                rules = policy.for_phone(p.id)
                kind = "full access" if rules.unrestricted() else rules.preset
                print(f"{p.name} ({p.id[:8]}): {kind}\n{policy.summary(rules)}")
            return
        if args.action == "reset":
            if not phones and policy.load_all() == {}:
                print("No rules set.")
                return
            if not confirm("Give every phone full access again"):
                raise SystemExit("Not changed.")
            policy.save_all({})
            print("Every phone has full access again.")
            return
        phone = _one_phone(phones, args.phone)
        current = policy.for_phone(phone.id)
        # from full access, a first rule narrows one thing; the rest stays as it was (home: write + delete)
        folders = {"~": policy.FULL} if current.full_access else dict(current.folders)
        apps = dict(current.apps)
        default = current.apps_default
        levels = "|".join(policy.LEVELS)
        if args.action == "preset":
            if args.arg not in policy.presets():
                raise SystemExit(f"Presets: {', '.join(policy.presets())}")
            new = policy.presets()[args.arg]
        else:
            if args.action == "folder":
                if not args.arg or args.level not in policy.LEVELS:
                    raise SystemExit(f"Usage: lapwing policy folder PATH {{{levels}}} [--delete]")
                folders = {k: r for k, r in folders.items() if policy._expand(k) != policy._expand(args.arg)}
                folders[args.arg] = policy.FolderRule(level=args.level, delete=args.delete and args.level == "write")
            elif args.action == "unset":
                kept = {k: r for k, r in folders.items() if policy._expand(k) != policy._expand(args.arg or "")}
                if len(kept) == len(folders):
                    raise SystemExit(f"{args.arg} has no rule of its own.")
                folders = kept
            elif args.action == "app":
                if not args.arg or args.level not in policy.LEVELS:
                    raise SystemExit(f"Usage: lapwing policy app NAME {{{levels}}}")
                key, name = _app_key(args.arg)
                apps = {k: r for k, r in apps.items() if k.casefold() not in (key, args.arg.casefold())}
                apps[key] = policy.AppRule(level=args.level, name=name)
            elif args.action == "unset-app":
                key, _ = _app_key(args.arg or "")
                kept = {k: r for k, r in apps.items() if k.casefold() not in (key, (args.arg or "").casefold())}
                if len(kept) == len(apps):
                    raise SystemExit(f"{args.arg} has no rule of its own.")
                apps = kept
            else:  # apps-default
                if args.arg not in policy.LEVELS:
                    raise SystemExit(f"Usage: lapwing policy apps-default {{{levels}}}")
                default = args.arg
            new = policy.Policy(preset="custom", folders=folders, apps=apps, apps_default=default)
        saved = policy.change(phone.id, new, confirm)
    except policy.PolicyError as e:
        raise SystemExit(str(e)) from None
    print(f"{phone.name}: {'full access' if saved.unrestricted() else saved.preset}\n{policy.summary(saved)}")
    print("Applies to the next request from the phone.")


def cmd_run(_: argparse.Namespace) -> None:
    import faulthandler

    from .runtime import Runtime

    faulthandler.enable()  # if a system call ever crashes the process, print where instead of exiting silently

    asyncio.run(Runtime(Settings.load()).run())


def cmd_check(_: argparse.Namespace) -> None:
    """Try each part of the live screen on its own and print each step before it runs, so if one crashes
    the process, the last line printed names it."""
    import faulthandler
    import os
    import platform

    faulthandler.enable()

    def step(name: str) -> None:
        print(f"... {name}", flush=True)

    print(f"Python {platform.python_version()} on {platform.platform()}", flush=True)
    from .osinfo import IS_WINDOWS

    if IS_WINDOWS:
        from . import win

        step("screen scaling")
        win.dpi_aware()
        step("lock status")
        print(f"    locked: {win.is_locked()}", flush=True)
        step("keep awake")
        win.keep_awake(True)

    step("screen capture")
    import mss
    import numpy as np

    with mss.mss() as sct:
        mon = sct.monitors[1]
        frame = np.asarray(sct.grab(mon))
    print(f"    screen {mon['width']}x{mon['height']}, frame {frame.shape}", flush=True)

    step("LiveKit library")
    from livekit import rtc

    print(f"    livekit {rtc.__version__}", flush=True)

    async def live() -> None:
        from .stream.screen import ScreenPublisher

        s = Settings.load()
        token = device_token()
        if not token:
            print("    not paired: skipping the LiveKit connection", flush=True)
            return
        step("LiveKit token from the server")
        url, lk_token = await ScreenPublisher(s.server_url, token)._token()
        step("LiveKit room")
        room = rtc.Room()
        key = os.urandom(32).hex().encode()
        opts = rtc.RoomOptions(encryption=rtc.E2EEOptions(key_provider_options=rtc.KeyProviderOptions(shared_key=key)))
        step("LiveKit connect (end-to-end encrypted)")
        await room.connect(url, lk_token, opts)
        try:
            w, h = 640, 360
            step("video track")
            source = rtc.VideoSource(w, h)
            track = rtc.LocalVideoTrack.create_video_track("screen", source)
            step("publish track")
            pub = await room.local_participant.publish_track(
                track, rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_SCREENSHARE))
            step("send frames")
            for _ in range(20):
                source.capture_frame(rtc.VideoFrame(w, h, rtc.VideoBufferType.RGBA, bytes(w * h * 4)))
                await asyncio.sleep(0.05)
            await room.local_participant.unpublish_track(pub.sid)
        finally:
            step("LiveKit disconnect")
            await room.disconnect()

    asyncio.run(live())

    async def ai() -> None:
        from .agent.llm import MODEL_GROUP, build_router

        step("AI model (one short request)")
        try:
            router = build_router(Settings.load())
        except RuntimeError as e:  # no keys yet
            print(f"    skipped: {e}", flush=True)
            return
        r = await router.acompletion(model=MODEL_GROUP, max_tokens=400,
                                     messages=[{"role": "user", "content": "Reply with the single word: ok"}])
        print(f"    {getattr(r, 'model', '?')}: {(r.choices[0].message.content or '').strip()[:40]!r}", flush=True)

    asyncio.run(ai())
    print("All checks passed.", flush=True)


def cmd_setup(_: argparse.Namespace) -> None:
    from .setup.wizard import run_wizard

    run_wizard()


def cmd_status(_: argparse.Namespace) -> None:
    from . import e2ee

    s = Settings.load()
    phones = e2ee.load_phones()
    print(f"server:    {s.server_url}\ndevice_id: {s.device_id}\npaired:    {bool(device_token())}")
    print(f"phones:    {', '.join(p.name for p in phones.values()) or 'none'}")
    print(f"providers: {[p.name for p in s.providers] or '(defaults)'}\nprivate:   {s.private_mode}")


def cmd_unpair(_: argparse.Namespace) -> None:
    """Forget this laptop's identity, phones and device token (e.g. before giving the laptop away)."""
    from .e2ee import forget_all

    s = Settings.load()
    forget_all()
    s.device_id = None
    s.save()
    print("Unpaired. Also remove this laptop in the phone app (long-press it → Remove). "
          "Run `lapwing pair` to pair again.")


def cmd_unlock(args: argparse.Namespace) -> None:
    from .unlock import cli

    raise SystemExit(cli(args.action, args.print, args.dialogs))


def cmd_mcp(args: argparse.Namespace) -> None:
    """Manage MCP servers (their tools become agent tools). Restart the agent after changes."""
    import getpass

    from .config import MCPServerConfig, set_secret

    s = Settings.load()
    if args.action == "add":
        if not args.name or not (args.url or args.command):
            raise SystemExit("usage: lapwing mcp add NAME --url URL | lapwing mcp add NAME -- COMMAND [ARGS…]")
        env = dict(kv.split("=", 1) for kv in args.env or [])
        headers = dict(kv.split("=", 1) for kv in args.header or [])
        cmd = args.command[1:] if args.command and args.command[0] == "--" else args.command
        s.mcp_servers[args.name] = MCPServerConfig(
            url=args.url, command=cmd[0] if cmd else None, args=cmd[1:] if cmd else [], env=env, headers=headers,
            approve=args.approve)
        s.save()
        print(f"Added {args.name}. Checking it…")
        args.action = "list"
    if args.action == "remove":
        if s.mcp_servers.pop(args.name or "", None) is None:
            raise SystemExit(f"no MCP server named {args.name!r}")
        s.save()
        print(f"Removed {args.name}. Restart the agent to apply.")
        return
    if args.action == "secret":
        if not args.name:
            raise SystemExit("usage: lapwing mcp secret NAME   (then use \"keychain:NAME\" in env or headers)")
        set_secret(f"mcp:{args.name}", getpass.getpass(f"Value for {args.name} (hidden): "))
        print(f'Saved. Use "keychain:{args.name}" as an env or header value.')
        return
    if not s.mcp_servers:
        print("No MCP servers. Add one, e.g.:\n"
              "  lapwing mcp add files -- npx -y @modelcontextprotocol/server-filesystem ~/Documents")
        return

    async def check() -> None:
        from .mcp_bridge import MCPManager
        from .tools import Registry

        only = {args.name: s.mcp_servers[args.name]} if args.name in s.mcp_servers else s.mcp_servers
        reg = Registry([])
        m = MCPManager(s.model_copy(update={"mcp_servers": only}), reg)
        m.start()
        await m.wait_ready()
        for name in only:
            print(f"{name}: {m.status.get(name, 'disabled')}")
            for t in sorted(n for n in reg.names() if n.startswith(f"{name}__")):
                tool = reg.get(t)
                print(f"  {t}  [{tool.risk_for({})}]  {tool.description[len(name) + 3:][:70]}")
        await m.stop()

    asyncio.run(check())


def cmd_tray(_: argparse.Namespace) -> None:
    from .osinfo import IS_WINDOWS

    if not IS_WINDOWS:
        raise SystemExit("The tray app is for Windows; on a Mac use the menu bar app (desktop/macos).")
    from .tray import main as tray_main

    tray_main()


def main() -> None:
    if sys.argv[1:2] == ["screen-worker"]:  # the live screen's own process (see stream/process.py)
        from .stream.worker import main as worker_main

        worker_main()
        return
    ap = argparse.ArgumentParser(prog="lapwing")
    ap.add_argument("-v", "--verbose", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("setup", help="configure free LLM providers").set_defaults(fn=cmd_setup)
    p = sub.add_parser("pair", help="show a QR code to pair a phone (first phone or another one)")
    p.add_argument("--server", help="backend URL (saved for next time)")
    p.add_argument("--json", action="store_true", help="machine-readable output (used by the menu bar app)")
    p.set_defaults(fn=cmd_pair)
    p = sub.add_parser("invite", help="a link for someone to watch this computer (you let them in here)")
    p.add_argument("--minutes", type=int, default=60, choices=[30, 60, 240], help="how long the link works")
    p.add_argument("--control", action="append", metavar="APP", help="an app they may use (repeat for more)")
    p.add_argument("--list", action="store_true", help="the invites now open")
    p.add_argument("--stop", metavar="ID|all", help="end an invite (and its guest's session)")
    p.set_defaults(fn=cmd_invite)
    p = sub.add_parser("phones", help="list paired phones, or remove one")
    p.add_argument("--remove", metavar="ID_OR_NAME")
    p.set_defaults(fn=cmd_phones)
    p = sub.add_parser("policy", help="what each paired phone may see and use (folder and app rules)",
                       description="show | preset {owner,trusted,viewer,guest} | folder PATH LEVEL [--delete] | "
                                   "unset PATH | app NAME LEVEL | unset-app NAME | apps-default LEVEL | reset. "
                                   "Levels: none, view, read, write. Loosening needs Touch ID, or no phone "
                                   "connected.")
    p.add_argument("action", nargs="?", default="show",
                   choices=["show", "preset", "folder", "unset", "app", "unset-app", "apps-default", "reset"])
    p.add_argument("arg", nargs="?", help="preset name, folder path, app name, or the default app level")
    p.add_argument("level", nargs="?", help="for folder and app: none, view, read or write")
    p.add_argument("--delete", action="store_true", help="for folder ... write: also allow deleting")
    p.add_argument("--phone", metavar="ID_OR_NAME", help="which phone (default: the only one)")
    p.set_defaults(fn=cmd_policy)
    sub.add_parser("run", help="start the agent").set_defaults(fn=cmd_run)
    sub.add_parser("status").set_defaults(fn=cmd_status)
    sub.add_parser("check", help="test screen capture and the live screen step by step").set_defaults(fn=cmd_check)
    sub.add_parser("unpair", help="forget this laptop's pairing and keys").set_defaults(fn=cmd_unpair)
    sub.add_parser("tray", help="Windows: run as an icon by the clock (starts the agent)").set_defaults(fn=cmd_tray)
    p = sub.add_parser("mcp", help="connect MCP servers: their tools become agent tools")
    p.add_argument("action", choices=["list", "add", "remove", "secret"])
    p.add_argument("name", nargs="?")
    p.add_argument("--url", help="remote server (Streamable HTTP)")
    p.add_argument("--env", action="append", metavar="KEY=VALUE",
                   help="for local servers; value may be keychain:NAME")
    p.add_argument("--header", action="append", metavar="KEY=VALUE",
                   help="for remote servers; value may be keychain:NAME")
    p.add_argument("--approve", choices=["once", "always", "never"], default="once",
                   help="once per task (default), every call, or never ask")
    p.add_argument("command", nargs=argparse.REMAINDER, help="-- COMMAND ARGS… for a local server")
    p.set_defaults(fn=cmd_mcp)
    p = sub.add_parser("unlock", help="Windows: let your phone type on the lock screen (needs an admin's OK)")
    p.add_argument("action", choices=["enable", "disable", "status"])
    p.add_argument("--print", action="store_true", help="print the phone's code instead of showing a QR window")
    p.add_argument("--dialogs", action="store_true", help=argparse.SUPPRESS)  # from the tray: messages in windows
    p.set_defaults(fn=cmd_unlock)
    args = ap.parse_args()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    from .osinfo import IS_WINDOWS

    if IS_WINDOWS:  # before anything opens a connection
        from . import win

        win.trust_bundled_certs()
    args.fn(args)


if __name__ == "__main__":
    main()
