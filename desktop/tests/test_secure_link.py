import json
import time

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from deskpilot_agent import e2ee, pair
from deskpilot_agent.config import Settings
from deskpilot_agent.connection.secure import SecureLink


class Wire:
    def __init__(self):
        self.out = []

    async def send(self, t, p=None, sid=None):
        self.out.append((t, p or {}))


def make_phone(device_id="dev-1"):
    key = bytes(range(32))
    pub = e2ee.raw_pub(X25519PrivateKey.generate())
    pid = e2ee.phone_id(pub)
    rec = e2ee.Phone(id=pid, name="iPhone", pub=e2ee.b64e(pub), key=e2ee.b64e(key), added=0)
    return rec, e2ee.PairKeys(key, device_id, pid)


async def test_only_paired_phones_get_through_and_each_gets_its_own_copy():
    a, a_keys = make_phone()
    b, b_keys = make_phone()
    b_keys_laptop_view = e2ee.PairKeys(bytes(range(32)), "dev-1", b.id)
    store = {a.id: a}
    wire = Wire()
    link = SecureLink(Settings(device_id="dev-1"), wire.send, phones_loader=lambda: dict(store))

    # phone A → laptop
    env = await link.receive({"type": "e2ee.msg", "payload": {"from": a.id, "c": a_keys.seal_json(
        {"type": "chat.user", "payload": {"text": "hi"}, "session_id": "s"}, "p2d")}})
    assert env == {"type": "chat.user", "payload": {"text": "hi"}, "session_id": "s", "phone": a.id}

    # phone B isn't paired: rejected, nothing decrypted
    assert await link.receive({"type": "e2ee.msg", "payload": {"from": b.id, "c": b_keys.seal_json(
        {"type": "chat.user"}, "p2d")}}) is None
    assert wire.out[-1][0] == "e2ee.reject" and wire.out[-1][1]["to"] == b.id

    # unencrypted commands are dropped outright
    assert await link.receive({"type": "chat.user", "payload": {"text": "rm -rf ~"}}) is None

    # B gets paired while the agent runs (e.g. `lapwing pair` in another process): picked up on demand
    store[b.id] = b
    env = await link.receive({"type": "e2ee.msg", "payload": {"from": b.id, "c": b_keys.seal_json(
        {"type": "stream.start"}, "p2d")}})
    assert env["phone"] == b.id

    # laptop → phones: one sealed copy each; `to` restricts it
    wire.out.clear()
    await link.send("chat.agent.done", {"text": "secret"}, "s")
    assert sorted(p["to"] for t, p in wire.out if t == "e2ee.msg") == sorted([a.id, b.id])
    copy_for_a = next(p["c"] for t, p in wire.out if p.get("to") == a.id)
    assert "secret" not in copy_for_a
    assert e2ee.PairKeys(bytes(range(32)), "dev-1", a.id).open_json(copy_for_a, "d2p")["payload"]["text"] == "secret"
    with pytest.raises(ValueError):  # B can't read A's copy
        b_keys_laptop_view.open_json(copy_for_a, "d2p")
    wire.out.clear()
    await link.send("voice.text", {"text": "x"}, "s", to=[b.id])
    assert [p["to"] for _, p in wire.out] == [b.id]


async def test_qr_pairing_end_to_end_with_a_simulated_backend_and_phone(monkeypatch, tmp_path):
    """The laptop offers; a 'phone' claims with a MAC made from the QR secret; the laptop verifies it."""
    monkeypatch.setattr(Settings, "save", lambda self: None)
    stored = {}
    laptop_priv = X25519PrivateKey.generate()
    monkeypatch.setattr(e2ee, "load_identity", lambda create=True: laptop_priv)
    # a phone paired earlier: one laptop has one phone, so this pairing replaces it
    phones = {"old": e2ee.Phone(id="old", name="Old phone", pub="", key=e2ee.b64e(bytes(32)), added=0)}
    monkeypatch.setattr(e2ee, "load_phones", lambda: dict(phones))
    monkeypatch.setattr(e2ee, "save_phones", lambda p: (phones.clear(), phones.update(p)))
    monkeypatch.setattr(pair, "set_secret", lambda k, v: stored.__setitem__("secret:" + k, v))
    monkeypatch.setattr(pair, "device_token", lambda: None)

    phone_priv = X25519PrivateKey.generate()
    phone_pub = e2ee.raw_pub(phone_priv)
    qr = {}
    state = {"claimed": False}

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/pairing/offer":
            body = json.loads(req.content)
            assert "x=" not in str(body) and len(body["token_hash"]) == 64  # no secret reaches the backend
            return httpx.Response(200, json={"offer_id": "off-1", "expires_at": "x"})
        if req.url.path == "/api/pairing/offer/off-1":
            if not state["claimed"]:  # the phone "scans" between polls
                state["claimed"] = True
                return httpx.Response(200, json={"status": "open"})
            q = qr["params"]
            secret, laptop_pub = e2ee.b64ud(q["x"]), e2ee.b64ud(q["k"])
            mac = e2ee.claim_mac(secret, "off-1", laptop_pub, phone_pub)
            return httpx.Response(200, json={"status": "claimed", "device_id": "dev-9", "phone": {
                "pub": e2ee.b64e(phone_pub), "name": "Pixel", "mac": e2ee.b64e(mac)}})
        return httpx.Response(404)

    def on_qr(url, _exp):
        from urllib.parse import parse_qs, urlparse
        qr["params"] = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}

    settings = Settings(server_url="https://backend.test")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        phone = await pair.pair(settings, on_qr, http=http)

    assert phone.name == "Pixel" and settings.device_id == "dev-9" and "secret:device_token" in stored
    # both sides derived the same key: the laptop's stored key opens what the phone seals
    q = qr["params"]
    phone_side_key = e2ee.pair_key(e2ee.x25519_shared(phone_priv, e2ee.b64ud(q["k"])), e2ee.b64ud(q["x"]),
                                   "off-1", e2ee.b64ud(q["k"]), phone_pub)
    assert e2ee.b64d(phones[phone.id].key) == phone_side_key
    assert list(phones) == [phone.id]  # the old phone's key is gone


async def test_pairing_refuses_a_swapped_phone_key(monkeypatch):
    """A backend that replaces the phone's key can't produce the MAC: pairing must fail."""
    monkeypatch.setattr(Settings, "save", lambda self: None)
    monkeypatch.setattr(e2ee, "load_identity", lambda create=True: X25519PrivateKey.generate())
    monkeypatch.setattr(e2ee, "load_phones", lambda: {})
    monkeypatch.setattr(e2ee, "save_phones", lambda p: pytest.fail("must not save"))
    monkeypatch.setattr(pair, "device_token", lambda: None)
    mitm_pub = e2ee.raw_pub(X25519PrivateKey.generate())

    def handler(req):
        if req.url.path == "/api/pairing/offer":
            return httpx.Response(200, json={"offer_id": "off-1", "expires_at": "x"})
        return httpx.Response(200, json={"status": "claimed", "device_id": "d", "phone": {
            "pub": e2ee.b64e(mitm_pub), "name": "evil", "mac": e2ee.b64e(b"\x00" * 32)}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(pair.PairingError, match="proof"):
            await pair.pair(Settings(server_url="https://backend.test"), lambda *_: None, http=http)


def test_phone_record_roundtrip():
    rec, _ = make_phone()
    assert e2ee.Phone(**json.loads(json.dumps(rec.__dict__))) == rec
    assert time.time() > 0


def test_forget_pairing_keeps_the_laptop_identity(monkeypatch):
    import keyring

    deleted = []
    monkeypatch.setattr(Settings, "save", lambda self: None)
    monkeypatch.setattr(keyring, "delete_password", lambda svc, name: deleted.append(name))
    s = Settings(server_url="https://backend.test", device_id="dev-1")
    pair.forget_pairing(s)
    assert set(deleted) == {e2ee.PHONES, "device_token"} and s.device_id is None


async def test_a_revoked_token_means_removed(monkeypatch):
    """The backend answers 401 once the laptop was removed on the phone: stop, don't retry forever."""
    import websockets
    from websockets.http11 import Response

    from deskpilot_agent.connection import ws_client

    def refuse(*_a, **_k):
        raise websockets.InvalidStatus(Response(401, "Unauthorized", websockets.Headers()))

    monkeypatch.setattr(ws_client.websockets, "connect", refuse)
    ch = ws_client.ControlChannel("https://backend.test", "old-token", lambda env: None)
    with pytest.raises(ws_client.Removed):
        await ch.run_forever()


async def _pair_as(monkeypatch, kind, phones, rules=None):
    """Runs pairing against a simulated backend; a client with a fresh key claims it. Returns (client, url)."""
    monkeypatch.setattr(Settings, "save", lambda self: None)
    laptop_priv = X25519PrivateKey.generate()
    monkeypatch.setattr(e2ee, "load_identity", lambda create=True: laptop_priv)
    monkeypatch.setattr(e2ee, "load_phones", lambda: dict(phones))
    monkeypatch.setattr(e2ee, "save_phones", lambda p: (phones.clear(), phones.update(p)))
    monkeypatch.setattr(pair, "set_secret", lambda k, v: None)
    monkeypatch.setattr(pair, "device_token", lambda: "existing-device-token")
    client_pub = e2ee.raw_pub(X25519PrivateKey.generate())
    seen = {}

    def on_qr(url, _exp):
        seen["url"] = url

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/pairing/offer":
            return httpx.Response(200, json={"offer_id": "off-2", "expires_at": "x"})
        from urllib.parse import parse_qs, urlparse
        u = urlparse(seen["url"])
        q = {k: v[0] for k, v in parse_qs(u.fragment or u.query).items()}
        mac = e2ee.claim_mac(e2ee.b64ud(q["x"]), "off-2", e2ee.b64ud(q["k"]), client_pub)
        return httpx.Response(200, json={"status": "claimed", "device_id": "dev-1", "phone": {
            "pub": e2ee.b64e(client_pub), "name": "Chrome on Windows", "mac": e2ee.b64e(mac)}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        got = await pair.pair(Settings(server_url="https://backend.test", device_id="dev-1"), on_qr, http=http,
                              kind=kind, rules=rules)
    return got, seen["url"]


def _phone(pid, kind="phone"):
    return e2ee.Phone(id=pid, name=pid, pub="", key=e2ee.b64e(bytes(32)), added=0, kind=kind)


async def test_a_browser_is_added_next_to_the_phone_with_the_rules_chosen_here(monkeypatch):
    from deskpilot_agent import policy

    phones = {"iphone": _phone("iphone")}
    browser, url = await _pair_as(monkeypatch, "browser", phones, rules=policy.presets()["guest"])
    assert set(phones) == {"iphone", browser.id} and phones[browser.id].kind == "browser"
    assert policy.for_phone(browser.id).preset == "guest"
    # a https link to the web app; the secret and the laptop's key only in the fragment (never sent)
    assert url.startswith("https://backend.test/app/pair#")
    before, frag = url.split("#", 1)
    assert "x=" in frag and "k=" in frag and "x=" not in before and "?" not in before


async def test_a_new_phone_replaces_the_old_phone_but_keeps_browsers(monkeypatch):
    phones = {"old": _phone("old"), "chrome": _phone("chrome", "browser")}
    new, url = await _pair_as(monkeypatch, "phone", phones)
    assert set(phones) == {"chrome", new.id} and url.startswith("lapwing://pair?")


def test_old_records_without_a_kind_are_phones():
    rec = e2ee.Phone(**{"id": "a", "name": "iPhone", "pub": "", "key": "", "added": 0})
    assert rec.kind == "phone"
