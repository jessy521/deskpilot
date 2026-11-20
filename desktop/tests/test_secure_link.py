import pytest
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from deskpilot_agent import e2ee
from deskpilot_agent.config import Settings
from deskpilot_agent.connection.secure import SecureLink


class Wire:
    def __init__(self):
        self.out = []

    async def send(self, t, p=None, sid=None):
        self.out.append((t, p or {}))

    def last(self, t):
        return next(p for typ, p in reversed(self.out) if typ == t)


@pytest.fixture
def setup(monkeypatch):
    monkeypatch.setattr(Settings, "save", lambda self: None)  # never touch the real config
    store = {}

    def make(confirm_answer=True, enabled=False, shown=None):
        wire = Wire()
        settings = Settings(device_id="dev-1", e2ee_enabled=enabled)

        async def confirm(code):
            if shown is not None:
                shown.append(code)
            return confirm_answer

        link = SecureLink(settings, wire.send, confirm=confirm, key_loader=lambda: store.get("k"),
                          key_creator=lambda: store.setdefault("k", bytes(range(32))))
        return link, wire, settings
    return make, store


async def phone_handshake(link, wire):
    priv = X25519PrivateKey.generate()
    pub = e2ee.raw_pub(priv)
    await link.receive({"type": "e2ee.hello", "payload": {"pub": e2ee.b64e(pub), "hid": "h1"}})
    offer = wire.last("e2ee.offer")
    desk_pub = e2ee.b64d(offer["pub"])
    hk = e2ee.handshake_keys(e2ee.x25519_shared(priv, desk_pub), "dev-1", pub, desk_pub)
    return hk


async def test_full_setup_then_everything_is_encrypted(setup):
    make, store = setup
    shown = []
    link, wire, settings = make(shown=shown)
    assert not link.enabled
    hk = await phone_handshake(link, wire)
    assert shown == [hk.code]  # the Mac dialog showed the same code the phone computed
    key = e2ee.unseal(hk.wrap_key, e2ee.b64d(wire.last("e2ee.key")["box"]), hk.transcript)
    assert key == store["k"] and link.enabled and settings.e2ee_enabled

    phone = e2ee.DeviceKeys(key, "dev-1")
    # laptop → phone is sealed
    await link.send("chat.agent.done", {"text": "secret"}, "s1")
    t, p = wire.out[-1]
    assert t == "e2ee.msg" and "secret" not in p["c"]
    assert phone.open_json(p["c"], "d2p") == {"type": "chat.agent.done", "payload": {"text": "secret"},
                                              "session_id": "s1"}
    # phone → laptop sealed message is opened
    box = phone.seal_json({"type": "chat.user", "payload": {"text": "hi"}, "session_id": "s1"}, "p2d")
    env = await link.receive({"type": "e2ee.msg", "payload": {"c": box}})
    assert env == {"type": "chat.user", "payload": {"text": "hi"}, "session_id": "s1"}
    # plaintext commands are refused now (a compromised backend can't inject them)
    assert await link.receive({"type": "chat.user", "payload": {"text": "rm -rf"}}) is None
    assert wire.last("error")["code"] == "e2ee_required"
    assert await link.receive({"type": "ping", "payload": {}}) is not None


async def test_denied_on_the_mac_sends_no_key(setup):
    make, store = setup
    link, wire, settings = make(confirm_answer=False)
    await phone_handshake(link, wire)
    assert wire.last("e2ee.denied")["reason"] == "denied on the Mac"
    assert not any(t == "e2ee.key" for t, _ in wire.out)
    assert not link.enabled and not settings.e2ee_enabled and "k" not in store


async def test_second_phone_gets_the_same_device_key(setup):
    make, _store = setup
    link, wire, _ = make()
    hk1 = await phone_handshake(link, wire)
    k1 = e2ee.unseal(hk1.wrap_key, e2ee.b64d(wire.last("e2ee.key")["box"]), hk1.transcript)
    hk2 = await phone_handshake(link, wire)
    k2 = e2ee.unseal(hk2.wrap_key, e2ee.b64d(wire.last("e2ee.key")["box"]), hk2.transcript)
    assert k1 == k2 and hk1.code != hk2.code


async def test_restart_with_encryption_enabled_loads_key_and_requires_it(setup):
    make, store = setup
    store["k"] = bytes(range(32))
    link, _wire, _ = make(enabled=True)
    assert link.enabled
    assert await link.receive({"type": "stream.start", "payload": {}}) is None
    assert await link.receive({"type": "e2ee.msg", "payload": {"c": "garbage"}}) is None
