"""File transfer: the whole protocol between two ends, with real files on disk."""
import asyncio
import hashlib
import os

from deskpilot_agent import transfer
from deskpilot_agent.transfer import FileTransfers, safe_name, unique_path


def wire(tmp_path, drop_chunk=None):
    """A computer and a 'phone' talking to each other (the receiving logic is the same on both ends)."""
    phone_dir, comp_dir = tmp_path / "phone", tmp_path / "comp"
    log = []
    comp = FileTransfers(None, folder=comp_dir)
    phone = FileTransfers(None, folder=phone_dir)

    async def comp_send(type_, payload=None, sid=None, to=None):
        log.append(("c→p", type_))
        if drop_chunk is not None and type_ == "file.chunk" and payload["seq"] == drop_chunk:
            d = payload["data"]  # one character changed mid-chunk: same length, different bytes
            payload = {**payload, "data": d[:100] + ("B" if d[100] != "B" else "C") + d[101:]}
        await phone.handle(type_, payload, sid, "comp")

    async def phone_send(type_, payload=None, sid=None, to=None):
        log.append(("p→c", type_))
        await comp.handle(type_, payload, sid, "p1")

    comp._send, phone._send = comp_send, phone_send
    return comp, phone, phone_dir, comp_dir, log


async def test_a_file_arrives_whole_and_identical(tmp_path):
    comp, _, phone_dir, _, log = wire(tmp_path)
    src = tmp_path / "report.pdf"
    data = os.urandom(transfer.CHUNK * 3 + 1234)  # several chunks, the last one partial
    src.write_bytes(data)
    r = await comp.send_file(src)
    assert r["ok"] and r["name"] == "report.pdf"
    got = phone_dir / "report.pdf"
    assert got.read_bytes() == data
    assert not list(phone_dir.glob(".*.part"))  # no leftovers
    assert [t for d, t in log if d == "c→p"].count("file.chunk") == 4


async def test_never_more_than_the_window_in_flight(tmp_path):
    comp, phone, _, _, _ = wire(tmp_path)
    in_flight, worst = 0, 0
    orig_send, orig_reply = comp._send, phone._send

    async def counting_comp(type_, payload=None, sid=None, to=None):
        nonlocal in_flight, worst
        if type_ == "file.chunk":
            in_flight += 1
            worst = max(worst, in_flight)
        await orig_send(type_, payload, sid, to)

    async def counting_phone(type_, payload=None, sid=None, to=None):
        nonlocal in_flight
        if type_ == "file.ack":
            in_flight -= 1
        await orig_reply(type_, payload, sid, to)

    comp._send, phone._send = counting_comp, counting_phone
    src = tmp_path / "big.bin"
    src.write_bytes(os.urandom(transfer.CHUNK * 10))
    assert (await comp.send_file(src))["ok"]
    assert worst <= transfer.WINDOW


async def test_a_damaged_file_is_not_kept(tmp_path):
    comp, _, phone_dir, _, _ = wire(tmp_path, drop_chunk=1)
    src = tmp_path / "photo.jpg"
    src.write_bytes(os.urandom(transfer.CHUNK * 2 + 10))
    r = await comp.send_file(src)
    assert not r["ok"] and "damaged" in r["error"]
    assert not (phone_dir / "photo.jpg").exists() and not list(phone_dir.glob(".*"))


async def test_upload_from_the_phone_never_overwrites(tmp_path):
    _, phone, _, comp_dir, _ = wire(tmp_path)
    comp_dir.mkdir()
    (comp_dir / "notes.txt").write_text("already here")
    src = tmp_path / "notes.txt"
    src.write_text("from the phone")
    assert (await phone.send_file(src))["ok"]  # phone → computer uses the same protocol
    assert (comp_dir / "notes.txt").read_text() == "already here"
    assert (comp_dir / "notes (1).txt").read_text() == "from the phone"


async def test_too_big_is_refused_before_anything_is_sent(tmp_path, monkeypatch):
    comp, _, _, _, log = wire(tmp_path)
    monkeypatch.setattr(transfer, "MAX_BYTES", 10)
    src = tmp_path / "x.bin"
    src.write_bytes(b"0123456789AB")
    r = await comp.send_file(src)
    assert not r["ok"] and log == []


async def test_offer_with_a_huge_size_is_rejected_by_the_receiver(tmp_path):
    sent = []

    async def send(type_, payload=None, sid=None, to=None):
        sent.append((type_, payload))

    ft = FileTransfers(send, folder=tmp_path)
    await ft.handle("file.offer", {"id": "a", "name": "x", "size": transfer.MAX_BYTES + 1}, None, "p1")
    assert sent[0][0] == "file.reject"


async def test_no_answer_from_the_phone(tmp_path, monkeypatch):
    async def send(*_a, **_k):
        return None

    monkeypatch.setattr(transfer, "ACCEPT_TIMEOUT_S", 0.05)
    src = tmp_path / "a.txt"
    src.write_text("hi")
    r = await FileTransfers(send).send_file(src)
    assert not r["ok"] and "didn't answer" in r["error"]


def test_names_are_made_safe():
    assert safe_name("../../etc/passwd") == "passwd"
    assert safe_name("..hidden") == "hidden"
    assert safe_name("a:b*c?.txt") == "a_b_c_.txt"
    assert safe_name("") == "file"


def test_unique_path(tmp_path):
    (tmp_path / "a.txt").write_text("1")
    (tmp_path / "a (1).txt").write_text("2")
    assert unique_path(tmp_path, "a.txt").name == "a (2).txt"


async def test_send_file_tool_respects_blocked_folders(tmp_path):
    from deskpilot_agent.config import Settings
    from deskpilot_agent.tools.files import SendFileToPhone

    secret = tmp_path / "secret" / "key.pem"
    secret.parent.mkdir()
    secret.write_text("x")
    s = Settings(allowed_roots=[str(tmp_path)], blocked_paths=[str(tmp_path / "secret")])

    class NoSend:
        async def send_file(self, _p):
            raise AssertionError("must not send")

    r = await SendFileToPhone(s, NoSend()).run(path=str(secret))
    assert not r.ok and "blocked" in r.output


async def test_hash_is_sha256_of_the_content(tmp_path):
    comp, _, phone_dir, _, _ = wire(tmp_path)
    src = tmp_path / "h.bin"
    src.write_bytes(b"abc" * 1000)
    await comp.send_file(src)
    assert hashlib.sha256((phone_dir / "h.bin").read_bytes()).hexdigest() == hashlib.sha256(b"abc" * 1000).hexdigest()
    await asyncio.sleep(0)


async def test_upload_survives_messages_handled_in_parallel(tmp_path):
    """Like the real agent: every incoming message gets its own task (ws_client._dispatch), and disk writes
    await. A chunk or `done` must never run in the middle of the chunk before it."""
    comp_dir = tmp_path / "comp"
    comp = FileTransfers(None, folder=comp_dir)
    phone = FileTransfers(None, folder=tmp_path / "phone")
    tasks = set()

    async def phone_send(type_, payload=None, sid=None, to=None):
        t = asyncio.create_task(comp.handle(type_, payload, sid, "p1"))
        tasks.add(t)

    async def comp_send(type_, payload=None, sid=None, to=None):
        t = asyncio.create_task(phone.handle(type_, payload, sid, "comp"))
        tasks.add(t)

    comp._send, phone._send = comp_send, phone_send
    data = os.urandom(transfer.CHUNK * 7 + 99)
    src = tmp_path / "photo.png"
    src.write_bytes(data)
    r = await phone.send_file(src)
    assert r["ok"], r
    assert (comp_dir / "photo.png").read_bytes() == data
    await asyncio.gather(*tasks)


async def test_a_lost_chunk_is_sent_again(tmp_path, monkeypatch):
    monkeypatch.setattr(transfer, "RESEND_S", 0.05)
    comp, _, phone_dir, _, _ = wire(tmp_path)
    orig, dropped = comp._send, []

    async def lossy(type_, payload=None, sid=None, to=None):
        if type_ == "file.chunk" and payload["seq"] == 2 and not dropped:
            dropped.append(2)  # lost on the way, once (a reconnect, a full buffer)
            return
        await orig(type_, payload, sid, to)

    comp._send = lossy
    data = os.urandom(transfer.CHUNK * 6 + 5)
    src = tmp_path / "video.mov"
    src.write_bytes(data)
    r = await comp.send_file(src)
    assert r["ok"], r
    assert (phone_dir / "video.mov").read_bytes() == data
    assert dropped == [2]


async def test_gives_up_when_acks_never_come(tmp_path, monkeypatch):
    monkeypatch.setattr(transfer, "RESEND_S", 0.02)
    sent = []
    ft = FileTransfers(None)

    async def send(type_, payload=None, sid=None, to=None):
        sent.append(type_)
        if type_ == "file.offer":
            asyncio.get_running_loop().call_soon(
                lambda: asyncio.ensure_future(ft.handle("file.accept", {"id": payload["id"]}, None, "p1")))

    ft._send = send
    src = tmp_path / "a.bin"
    src.write_bytes(os.urandom(transfer.CHUNK * 3))
    r = await ft.send_file(src)
    assert not r["ok"] and "stopped answering" in r["error"]
    assert sent[-1] == "file.cancel" and "file.done" not in sent
