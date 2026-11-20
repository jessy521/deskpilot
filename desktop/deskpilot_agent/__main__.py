"""CLI: deskpilot setup | pair | run | status | e2ee-reset"""
from __future__ import annotations

import argparse
import asyncio
import logging
import platform
import socket

import httpx

from .config import Settings, device_token, set_secret


def cmd_pair(args: argparse.Namespace) -> None:
    s = Settings.load()
    s.server_url = args.server or s.server_url
    r = httpx.post(f"{s.server_url.rstrip('/')}/api/pairing/complete", timeout=15, json={
        "code": args.code, "name": args.name or socket.gethostname(), "os": platform.system().lower()})
    if r.status_code != 200:
        raise SystemExit(f"Pairing failed: {r.json().get('error', r.text)}")
    d = r.json()
    set_secret("device_token", d["device_token"])
    s.device_id = d["device_id"]
    s.save()
    print(f"Paired ✓  device_id={s.device_id}. Now run: deskpilot run")


def cmd_run(_: argparse.Namespace) -> None:
    from .runtime import Runtime
    asyncio.run(Runtime(Settings.load()).run())


def cmd_setup(_: argparse.Namespace) -> None:
    from .setup.wizard import run_wizard
    run_wizard()


def cmd_status(_: argparse.Namespace) -> None:
    s = Settings.load()
    print(f"server:    {s.server_url}\ndevice_id: {s.device_id}\npaired:    {bool(device_token())}")
    print(f"providers: {[p.name for p in s.providers] or '(defaults)'}\nprivate:   {s.private_mode}")
    print(f"e2ee:      {'on' if s.e2ee_enabled else 'off'}")


def cmd_e2ee_reset(_: argparse.Namespace) -> None:
    """Forget the device key (e.g. a phone was lost). Every phone must set up encryption again."""
    from .e2ee import delete_device_key

    s = Settings.load()
    delete_device_key()
    s.e2ee_enabled = False
    s.save()
    print("Encryption key deleted. Restart DeskPilot, then set up encryption again from each phone.")


def main() -> None:
    ap = argparse.ArgumentParser(prog="deskpilot")
    ap.add_argument("-v", "--verbose", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("setup", help="configure free LLM providers").set_defaults(fn=cmd_setup)
    p = sub.add_parser("pair", help="pair this laptop using the code shown in the app")
    p.add_argument("--code", required=True)
    p.add_argument("--server")
    p.add_argument("--name")
    p.set_defaults(fn=cmd_pair)
    sub.add_parser("run", help="start the agent").set_defaults(fn=cmd_run)
    sub.add_parser("status").set_defaults(fn=cmd_status)
    sub.add_parser("e2ee-reset", help="forget the encryption key; phones must set up again").set_defaults(
        fn=cmd_e2ee_reset)
    args = ap.parse_args()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    args.fn(args)


if __name__ == "__main__":
    main()
