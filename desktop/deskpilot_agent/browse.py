"""The file browser: a paired client looks through this computer's folders and downloads, uploads, renames,
makes folders and moves things to the Trash, straight from disk (no AI). Every request is checked against
that client's folder rules (policy.py), Settings.allowed_roots and Settings.blocked_paths, exactly as the
agent's file tools are. Design: docs/superpowers/specs/2026-12-09-file-browser-design.md.

  fs.places {req}                → fs.places {req, places: [{name, path}]}
  fs.list   {req, path}          → fs.list {req, path, parent, can: {read, write, delete}, entries, more}
  fs.get    {req, path}          → fs.result {req, ok, error?}, then file.offer … file.done (transfer.py)
  fs.mkdir  {req, path, name}    → fs.result {req, ok, error?, path?}
  fs.rename {req, path, name}    → fs.result {req, ok, error?, path?}
  fs.trash  {req, path}          → fs.result {req, ok, error?}

Uploads into a folder are file.offer with `dir` (transfer.py, via check()).
"""
from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from . import policy
from .config import Settings
from .transfer import FileTransfers, safe_name

log = logging.getLogger(__name__)

MAX_ENTRIES = 1000
STANDARD = ("Desktop", "Documents", "Downloads")  # with full access, after Home

Send = Callable[..., Awaitable[None]]


class BrowseError(Exception):
    """A refusal or failure, in words for the person using the browser."""


def _show(p: Path) -> str:
    home = str(Path.home())
    s = str(p)
    return "~" + s[len(home):] if s == home or s.startswith(home + os.sep) else s


def _roots(settings: Settings) -> list[Path]:
    return [Path(r).expanduser().resolve() for r in settings.allowed_roots]


def _blocked(settings: Settings) -> list[Path]:
    return [Path(b).expanduser().resolve() for b in settings.blocked_paths]


def _reachable(settings: Settings, p: Path) -> bool:
    """Inside an allowed root and not in a blocked folder (whatever the rules say)."""
    inside = any(p.is_relative_to(r) for r in _roots(settings))
    return inside and not any(p.is_relative_to(b) for b in _blocked(settings))


def check(settings: Settings, path: str, need: policy.Level, client: str | None) -> Path:
    """The real path for a path the browser sent, if this client may do `need` with it; else BrowseError.
    Links and `..` are resolved first, so they're judged by where they lead."""
    raw = Path(str(path or ""))
    if not raw.is_absolute():
        raise BrowseError("That isn't a full path.")
    p = raw.resolve()
    if not _reachable(settings, p):
        policy.note_denial(client, f"{need} {_show(p)}")
        raise BrowseError(f"{_show(p)} isn't available to this browser.")
    try:
        policy.require(p, need, client, explicit=True)
    except PermissionError as e:
        raise BrowseError(str(e).replace("this phone", "this browser").replace("This phone", "This browser")) from e
    return p


def plain_name(name: Any) -> str:
    """A new name as typed: refused (not rewritten) unless it's already a plain file name."""
    n = str(name or "").strip()
    if not n or n in (".", "..") or safe_name(n) != n:
        raise BrowseError("Use a plain name, without / \\ : * ? \" < > | or a leading dot.")
    return n


def places(settings: Settings, rules: policy.Policy) -> list[dict]:
    """Where browsing starts. Full access: Home and its usual folders, then any other allowed root. With
    rules: each folder a rule lets this client see."""
    out: list[dict] = []
    seen: set[Path] = set()

    def add(name: str, p: Path) -> None:
        if p in seen or not p.is_dir() or not _reachable(settings, p):
            return
        seen.add(p)
        out.append({"name": name, "path": str(p)})

    if rules.paused:
        return []
    if rules.full_access:
        home = Path.home().resolve()
        add("Home", home)
        for sub in STANDARD:
            add(sub, home / sub)
        for r in _roots(settings):
            add(r.name or str(r), r)
        return out
    shown = sorted(Path(f).expanduser().resolve() for f, r in rules.folders.items() if r.at_least("view"))
    for p in shown:
        if any(p != q and p.is_relative_to(q) for q in shown):
            continue  # inside another place: reached from there
        add("Home" if p == Path.home().resolve() else (p.name or str(p)), p)
    return out


def listing(settings: Settings, rules: policy.Policy, path: str, client: str | None) -> dict:
    p = Path(str(path or ""))
    if p.is_absolute():
        p = p.resolve()
    # a folder the rules hide may still be walked through to reach an allowed folder inside it
    if not (p.is_absolute() and _reachable(settings, p) and rules.opens_inside(p, "view")
            and not rules.allows(p, "view")):
        p = check(settings, str(path), "view", client)
    if not p.is_dir():
        raise BrowseError(f"{_show(p)} isn't a folder (any more).")
    entries = []
    try:
        children = list(p.iterdir())
    except OSError as e:
        raise BrowseError(f"Can't open {_show(p)}: {e.strerror or e}") from e
    for e in children:
        try:
            real = e.resolve() if e.is_symlink() else e  # a link is judged by where it points
            if not _reachable(settings, real):
                continue
            is_dir = real.is_dir()
            if not (rules.allows(real, "view") or (is_dir and rules.opens_inside(real, "view"))):
                continue
            st = e.stat()
            entries.append({"name": e.name, "dir": is_dir, "size": 0 if is_dir else st.st_size,
                            "mtime": int(st.st_mtime)})
        except OSError:
            continue  # vanished, or a broken link
    entries.sort(key=lambda x: (not x["dir"], x["name"].casefold()))
    # going up stops at an allowed root; with rules, also at the top of each place
    tops = set(_roots(settings))
    if not rules.full_access:
        tops |= {Path(pl["path"]) for pl in places(settings, rules)}
    parent = None
    if p not in tops and p.parent != p and _reachable(settings, p.parent) and (
            rules.allows(p.parent, "view") or rules.opens_inside(p.parent, "view")):
        parent = str(p.parent)
    rule = rules.rule_for(p)
    return {
        "path": str(p),
        "parent": parent,
        "can": {"read": rule.at_least("read"), "write": rule.at_least("write"),
                "delete": rule.at_least("write") and rule.delete},
        "entries": entries[:MAX_ENTRIES],
        "more": len(entries) > MAX_ENTRIES,
    }


def make_folder(settings: Settings, path: str, name: Any, client: str | None) -> Path:
    folder = check(settings, path, "write", client)
    target = folder / plain_name(name)
    if target.exists():
        raise BrowseError(f"There's already something called {target.name} here.")
    target.mkdir()
    return target


def rename(settings: Settings, path: str, name: Any, client: str | None) -> Path:
    src = check(settings, path, "write", client)
    if src in _roots(settings) or src == Path.home().resolve():
        raise BrowseError("That folder can't be renamed from here.")
    dst = src.parent / plain_name(name)
    check(settings, str(dst), "write", client)
    if not src.exists():
        raise BrowseError("That isn't there any more.")
    if dst.exists() and not dst.samefile(src):  # (the same file: only the letter case changes)
        raise BrowseError(f"There's already something called {dst.name} here.")
    src.rename(dst)
    return dst


def trash(settings: Settings, path: str, client: str | None) -> Path:
    p = check(settings, path, "write", client)
    rule = policy.for_phone(client).rule_for(p)
    if not rule.delete:
        policy.note_denial(client, f"delete {_show(p)}")
        raise BrowseError(f"This browser may change files in {_show(p.parent)} but not delete them "
                          "(permission rules on the computer).")
    if p in _roots(settings) or p == Path.home().resolve():
        raise BrowseError("That folder can't be moved to the Trash from here.")
    if not p.exists():
        raise BrowseError("That isn't there any more.")
    from send2trash import send2trash

    send2trash(str(p))
    return p


class FileBrowser:
    """Answers fs.* from one paired client; replies go only to that client."""

    def __init__(self, settings: Settings, send: Send, transfers: FileTransfers):
        self.settings = settings
        self._send = send
        self.transfers = transfers

    async def handle(self, type_: str, p: dict, sid: str | None, client: str) -> None:
        req = str(p.get("req") or "")[:64]
        try:
            match type_:
                case "fs.places":
                    rules = await asyncio.to_thread(policy.for_phone, client)
                    found = await asyncio.to_thread(places, self.settings, rules)
                    await self._reply("fs.places", {"req": req, "places": found}, sid, client)
                case "fs.list":
                    rules = await asyncio.to_thread(policy.for_phone, client)
                    out = await asyncio.to_thread(listing, self.settings, rules, p.get("path"), client)
                    await self._reply("fs.list", {"req": req, **out}, sid, client)
                case "fs.get":
                    path = await asyncio.to_thread(check, self.settings, p.get("path"), "read", client)
                    if not path.is_file():
                        raise BrowseError("Only files can be downloaded (not folders), and it must still be there.")
                    await self._reply("fs.result", {"req": req, "ok": True}, sid, client)
                    self._audit(client, "download", path)
                    result = await self.transfers.send_file(path, to=[client])
                    if not result.get("ok", True):
                        log.info("browse: download of %s failed: %s", _show(path), result.get("error"))
                case "fs.mkdir":
                    made = await asyncio.to_thread(make_folder, self.settings, p.get("path"), p.get("name"), client)
                    self._audit(client, "mkdir", made)
                    await self._reply("fs.result", {"req": req, "ok": True, "path": str(made)}, sid, client)
                case "fs.rename":
                    moved = await asyncio.to_thread(rename, self.settings, p.get("path"), p.get("name"), client)
                    self._audit(client, "rename", moved, src=p.get("path"))
                    await self._reply("fs.result", {"req": req, "ok": True, "path": str(moved)}, sid, client)
                case "fs.trash":
                    gone = await asyncio.to_thread(trash, self.settings, p.get("path"), client)
                    self._audit(client, "trash", gone)
                    await self._reply("fs.result", {"req": req, "ok": True}, sid, client)
                case _:
                    return
        except BrowseError as e:
            await self._fail(type_, req, str(e), sid, client)
        except FileNotFoundError:
            await self._fail(type_, req, "That isn't there any more.", sid, client)
        except OSError as e:
            await self._fail(type_, req, f"The computer couldn't do that: {e.strerror or e}", sid, client)

    async def _fail(self, type_: str, req: str, error: str, sid: str | None, client: str) -> None:
        log.info("browse: %s refused: %s", type_, error)
        await self._reply("fs.result", {"req": req, "ok": False, "error": error}, sid, client)

    async def _reply(self, type_: str, payload: dict, sid: str | None, client: str) -> None:
        await self._send(type_, payload, sid, to=[client])

    @staticmethod
    def _audit(client: str, action: str, path: Path, **extra: Any) -> None:
        from .approvals import audit

        audit({"browse": action, "phone": client, "path": str(path), **extra})
