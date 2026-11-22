"""CLI: lapwing setup | pair | phones | run | status | unpair"""
from __future__ import annotations

import argparse
import asyncio
import logging

from .config import Settings, device_token


def cmd_pair(args: argparse.Namespace) -> None:
    from .pair import run_cli

    s = Settings.load()
    if args.server:
        s.server_url = args.server
        s.save()
    run_cli(s, as_json=args.json)


def cmd_phones(args: argparse.Namespace) -> None:
    from . import e2ee

    phones = e2ee.load_phones()
    if args.remove:
        want = args.remove.lower()
        match = [p for p in phones.values() if p.id.lower().startswith(want) or p.name.lower() == want]
        if len(match) != 1:
            raise SystemExit(f"No single phone matches {args.remove!r}. Run `lapwing phones` to list them.")
        del phones[match[0].id]
        e2ee.save_phones(phones)
        print(f"Removed {match[0].name}. It can no longer reach this laptop (restart Lapwing to apply now).")
        return
    if not phones:
        print("No phones paired. Run `lapwing pair`.")
    for p in phones.values():
        print(f"{p.id}  {p.name}")


def cmd_run(_: argparse.Namespace) -> None:
    import faulthandler

    from .runtime import Runtime

    faulthandler.enable()  # if a system call ever crashes the process, print where instead of exiting silently

    asyncio.run(Runtime(Settings.load()).run())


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


def main() -> None:
    ap = argparse.ArgumentParser(prog="lapwing")
    ap.add_argument("-v", "--verbose", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("setup", help="configure free LLM providers").set_defaults(fn=cmd_setup)
    p = sub.add_parser("pair", help="show a QR code to pair a phone (first phone or another one)")
    p.add_argument("--server", help="backend URL (saved for next time)")
    p.add_argument("--json", action="store_true", help="machine-readable output (used by the menu bar app)")
    p.set_defaults(fn=cmd_pair)
    p = sub.add_parser("phones", help="list paired phones, or remove one")
    p.add_argument("--remove", metavar="ID_OR_NAME")
    p.set_defaults(fn=cmd_phones)
    sub.add_parser("run", help="start the agent").set_defaults(fn=cmd_run)
    sub.add_parser("status").set_defaults(fn=cmd_status)
    sub.add_parser("unpair", help="forget this laptop's pairing and keys").set_defaults(fn=cmd_unpair)
    args = ap.parse_args()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    args.fn(args)


if __name__ == "__main__":
    main()
