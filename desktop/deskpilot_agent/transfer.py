"""File transfer between the phone and this computer, over the phones' end-to-end encrypted channel.

Either side can send. The sender offers, the receiver accepts, then 128 KB chunks follow, each acknowledged;
at most WINDOW are unacknowledged at a time, so nothing piles up in the backend (it drops messages for a
receiver that falls behind) or in the phone's socket (its keep-alive pings queue behind big uploads). A chunk
lost on the way (a reconnect, a full buffer) is sent again when acks stop coming; the receiver ignores
duplicates and gaps and acks what it has in order. `done` goes once every chunk is acked, and the receiver
checks the SHA-256 before keeping the file.

  file.offer  {id, name, size, mime}          sender → receiver
  file.accept {id}  /  file.reject {id, error} receiver → sender
  file.chunk  {id, seq, data}  (base64)        sender → receiver
  file.ack    {id, seq}   (highest seq received in order)   receiver → sender
  file.done   {id, sha256}                      sender → receiver
  file.saved  {id, name, path?, size} / file.failed {id, error}   receiver → sender
  file.cancel {id}                              either way

Files from the phone land in ~/Downloads/Lapwing (never overwriting anything). Files go to the phone when the
user asks the agent ("send me the report on my Desktop"): see SendFileToPhone.
"""
from __future__ import annotations

import asyncio
import base64
import binascii
import contextlib
import hashlib
import logging
import mimetypes
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

CHUNK = 128 * 1024
WINDOW = 16  # ~2 MB in flight: the relay is ~0.3 s away each way, so a small window caps the speed
MAX_BYTES = 200 * 1024 * 1024
IDLE_TIMEOUT_S = 120  # an upload with no chunk for this long is abandoned
RESEND_S = 10  # no new ack for this long: send the unacked chunks again
MAX_STALLS = 3  # ...up to this many times in a row, then give up
ACCEPT_TIMEOUT_S = 30

Send = Callable[..., Awaitable[None]]


def inbox() -> Path:
    return Path.home() / "Downloads" / "Lapwing"


def safe_name(name: str) -> str:
    """A plain file name: no folders, no control characters, not empty, not hidden."""
    # last part after any / or \ ourselves: on Windows Path() would also read "a:b" as drive a:
    name = re.split(r"[/\\]", str(name))[-1]
    name = re.sub(r"[\x00-\x1f\x7f:*?\"<>|]", "_", name).strip().lstrip(".")
    return name[:180] or "file"


def unique_path(folder: Path, name: str) -> Path:
    p = folder / name
    stem, suffix, n = p.stem, p.suffix, 1
    while p.exists():
        p = folder / f"{stem} ({n}){suffix}"
        n += 1
    return p


def human(n: int) -> str:
    size = float(n)
    for unit in ("bytes", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{n} bytes" if unit == "bytes" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{n} bytes"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while b := fh.read(1 << 20):
            h.update(b)
    return h.hexdigest()


@dataclass
class _Upload:  # phone → computer
    phone: str
    name: str
    size: int
    tmp: Path
    fh: Any
    sha: Any = field(default_factory=hashlib.sha256)
    received: int = 0
    next_seq: int = 0
    last: float = field(default_factory=time.monotonic)


@dataclass
class _Download:  # computer → phone
    accepted: asyncio.Future
    acked: int = -1
    ack_event: asyncio.Event = field(default_factory=asyncio.Event)
    result: asyncio.Future | None = None


class FileTransfers:
    def __init__(self, send: Send, folder: Path | None = None, settings: Any = None):
        self._send = send
        self.folder = folder
        self.settings = settings  # for uploads into a chosen folder (browse.check); None: only the inbox
        self._up: dict[str, _Upload] = {}
        self._down: dict[str, _Download] = {}
        self._reaper: asyncio.Task | None = None
        # Each incoming message is handled in its own task; writing a chunk awaits the disk, so without this
        # the next chunk (or `done`) could run in the middle of it.
        self._in_order = asyncio.Lock()

    # ---- incoming messages ----
    async def handle(self, type_: str, p: dict, sid: str | None, phone: str) -> None:
        fid = str(p.get("id") or "")
        if not fid:
            return
        match type_:
            case "file.offer" | "file.chunk" | "file.done" | "file.cancel":
                async with self._in_order:  # a FIFO lock, taken in arrival order
                    await self._incoming(type_, fid, p, sid, phone)
            case "file.accept" | "file.reject":
                if (d := self._down.get(fid)) and not d.accepted.done():
                    d.accepted.set_result(type_ == "file.accept" or str(p.get("error") or "refused"))
            case "file.ack":
                if d := self._down.get(fid):
                    d.acked = max(d.acked, int(p.get("seq", -1)))
                    d.ack_event.set()
            case "file.saved" | "file.failed":
                if d := self._down.get(fid):
                    self._settle(d, {"ok": type_ == "file.saved", **p})

    async def _incoming(self, type_: str, fid: str, p: dict, sid: str | None, phone: str) -> None:
        match type_:
            case "file.offer":
                await self._offer(fid, p, sid, phone)
            case "file.chunk":
                await self._chunk(fid, p, sid, phone)
            case "file.done":
                await self._done(fid, p, sid, phone)
            case "file.cancel":
                self._abort_upload(fid, "cancelled on the phone")
                if d := self._down.get(fid):
                    self._settle(d, {"ok": False, "error": "cancelled on the phone"})

    async def _reply(self, type_: str, payload: dict, sid: str | None, phone: str) -> None:
        await self._send(type_, payload, sid, to=[phone])

    async def _offer(self, fid: str, p: dict, sid: str | None, phone: str) -> None:
        if fid in self._up:  # the offer came twice (resent after a reconnect)
            await self._reply("file.accept", {"id": fid}, sid, phone)
            return
        size = int(p.get("size") or 0)
        name = safe_name(str(p.get("name") or "file"))
        if size <= 0 or size > MAX_BYTES:
            await self._reply("file.reject", {"id": fid, "error": f"Files up to {human(MAX_BYTES)} can be sent; "
                                              f"this one is {human(size)}."}, sid, phone)
            return
        folder = self.folder or inbox()
        from . import policy

        if p.get("dir") and self.settings is not None:  # the file browser: into the folder it shows
            from .browse import BrowseError, check

            try:
                folder = await asyncio.to_thread(check, self.settings, str(p["dir"]), "write", phone)
            except BrowseError as e:
                await self._reply("file.reject", {"id": fid, "error": str(e)}, sid, phone)
                return
            if not folder.is_dir():
                await self._reply("file.reject", {"id": fid, "error": "That folder isn't there any more."}, sid,
                                  phone)
                return
        else:
            try:
                policy.require(folder.resolve(), "write", phone, explicit=True)
            except PermissionError:
                await self._reply("file.reject", {"id": fid, "error": "This phone isn't allowed to save files on "
                                                  "the computer (permission rules on the computer)."}, sid, phone)
                return
        try:
            folder.mkdir(parents=True, exist_ok=True)
            tmp = folder / f".{name}.{fid[:8]}.part"
            fh = open(tmp, "wb")  # kept open across chunks; closed in _done / _abort_upload
        except OSError as e:
            await self._reply("file.reject", {"id": fid, "error": f"Can't save on the computer: {e}"}, sid, phone)
            return
        self._up[fid] = _Upload(phone, name, size, tmp, fh)
        self._start_reaper()
        log.info("file: receiving %s (%s) from the phone", name, human(size))
        await self._reply("file.accept", {"id": fid}, sid, phone)

    async def _chunk(self, fid: str, p: dict, sid: str | None, phone: str) -> None:
        u = self._up.get(fid)
        if u is None or u.phone != phone:
            return
        try:
            data = base64.b64decode(str(p.get("data") or ""), validate=True)
        except binascii.Error:
            data = b""
        seq = int(p.get("seq", -1))
        if seq != u.next_seq:  # a resent chunk we already have, or one after a lost one: ack what we have
            u.last = time.monotonic()
            await self._reply("file.ack", {"id": fid, "seq": u.next_seq - 1}, sid, phone)
            return
        if not data or u.received + len(data) > u.size:
            self._abort_upload(fid, "a chunk was empty or too big")
            await self._reply("file.failed", {"id": fid, "error": "The transfer got out of step; send it again."},
                              sid, phone)
            return
        try:
            await asyncio.to_thread(u.fh.write, data)
        except OSError as e:
            self._abort_upload(fid, str(e))
            await self._reply("file.failed", {"id": fid, "error": f"Can't write the file: {e}"}, sid, phone)
            return
        u.sha.update(data)
        u.received += len(data)
        u.next_seq += 1
        u.last = time.monotonic()
        await self._reply("file.ack", {"id": fid, "seq": u.next_seq - 1}, sid, phone)

    async def _done(self, fid: str, p: dict, sid: str | None, phone: str) -> None:
        u = self._up.pop(fid, None)
        if u is None or u.phone != phone:
            return
        u.fh.close()
        if u.received != u.size or u.sha.hexdigest() != str(p.get("sha256") or ""):
            u.tmp.unlink(missing_ok=True)
            log.warning("file: %s arrived incomplete or damaged (%s of %s); discarded", u.name, human(u.received),
                        human(u.size))
            await self._reply("file.failed", {"id": fid, "error": "The file arrived damaged; send it again."},
                              sid, phone)
            return
        final = unique_path(u.tmp.parent, u.name)
        u.tmp.rename(final)
        shown = str(final).replace(str(Path.home()), "~", 1)
        log.info("file: saved %s (%s)", shown, human(u.size))
        from .approvals import audit

        audit({"file": "received", "phone": phone, "path": str(final), "size": u.size})
        await self._reply("file.saved", {"id": fid, "name": final.name, "path": shown, "size": u.size}, sid, phone)

    def _abort_upload(self, fid: str, why: str) -> None:
        u = self._up.pop(fid, None)
        if u is None:
            return
        with contextlib.suppress(OSError):
            u.fh.close()
        u.tmp.unlink(missing_ok=True)
        log.info("file: dropped %s after %s of %s (%s)", u.name, human(u.received), human(u.size), why)

    def _start_reaper(self) -> None:
        if self._reaper is None or self._reaper.done():
            self._reaper = asyncio.create_task(self._reap())

    async def _reap(self) -> None:
        while self._up:
            await asyncio.sleep(10)
            now = time.monotonic()
            for fid, u in list(self._up.items()):
                if now - u.last > IDLE_TIMEOUT_S:
                    self._abort_upload(fid, "nothing arrived for 2 minutes")

    # ---- to the phone ----
    @staticmethod
    def _settle(d: _Download, result: dict) -> None:
        if not d.accepted.done():
            d.accepted.set_result(result.get("error") or "stopped")
        if d.result is not None and not d.result.done():
            d.result.set_result(result)
        d.ack_event.set()

    async def send_file(self, path: Path, to: list[str] | None = None) -> dict:
        """Send a file to the paired phone(s). Returns {ok, error?, name, size}."""
        size = path.stat().st_size
        if size <= 0 or size > MAX_BYTES:
            return {"ok": False, "error": f"Files up to {human(MAX_BYTES)} can be sent; this one is {human(size)}."}
        fid = uuid.uuid4().hex
        loop = asyncio.get_running_loop()
        d = _Download(accepted=loop.create_future(), result=loop.create_future())
        self._down[fid] = d
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        try:
            await self._send("file.offer", {"id": fid, "name": path.name, "size": size, "mime": mime}, None, to=to)
            try:
                answer = await asyncio.wait_for(d.accepted, ACCEPT_TIMEOUT_S)
            except TimeoutError:
                return {"ok": False, "error": "The phone didn't answer. Is the Lapwing app open?"}
            if answer is not True:
                return {"ok": False, "error": f"The phone refused it: {answer}"}
            sha = await asyncio.to_thread(_sha256, path)
            sent = await self._send_chunks(fid, path, size, d, to)
            if sent is not True:
                return sent
            await self._send("file.done", {"id": fid, "sha256": sha}, None, to=to)
            try:
                result = await asyncio.wait_for(d.result, RESEND_S * MAX_STALLS * 2)
            except TimeoutError:
                return {"ok": False, "error": "The phone didn't confirm it got the file."}
            log.info("file: sent %s (%s) to the phone: %s", path.name, human(size),
                     "ok" if result.get("ok") else result.get("error"))
            return {"name": path.name, "size": size, **result}
        finally:
            self._down.pop(fid, None)

    async def _send_chunks(self, fid: str, path: Path, size: int, d: _Download, to: list[str] | None) -> dict | bool:
        """Every chunk, until the phone has acked them all. True, or the result to return."""
        total = -(-size // CHUNK)
        nxt, stalls = 0, 0
        with path.open("rb") as fh:
            while d.acked < total - 1:
                if d.result.done():
                    return d.result.result()
                d.ack_event.clear()  # before sending, so an ack that comes meanwhile isn't missed
                before = d.acked
                nxt = max(nxt, d.acked + 1)
                while nxt < total and nxt - d.acked <= WINDOW:
                    fh.seek(nxt * CHUNK)
                    chunk = await asyncio.to_thread(fh.read, CHUNK)
                    await self._send("file.chunk", {"id": fid, "seq": nxt, "data": base64.b64encode(chunk).decode()},
                                     None, to=to)
                    nxt += 1
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(d.ack_event.wait(), RESEND_S)
                if d.acked > before:
                    stalls = 0
                elif not d.result.done():
                    stalls += 1
                    if stalls >= MAX_STALLS:
                        await self._send("file.cancel", {"id": fid}, None, to=to)
                        return {"ok": False, "error": "The phone stopped answering (connection lost?)."}
                    log.info("file: no answer from the phone for %ss; sending from chunk %d again", RESEND_S,
                             d.acked + 1)
                    nxt = d.acked + 1
        return True

    async def close(self) -> None:
        for fid in list(self._up):
            self._abort_upload(fid, "agent stopping")
        if self._reaper:
            self._reaper.cancel()
