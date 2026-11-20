"""E2EE crypto. The same vectors are checked in mobile/test/e2ee_test.dart so both sides must agree."""
import time

import pytest
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from deskpilot_agent import e2ee

PHONE = X25519PrivateKey.from_private_bytes(bytes(range(1, 33)))
DESK = X25519PrivateKey.from_private_bytes(bytes(range(33, 65)))
K = bytes(range(100, 132))

V = {
    "phone_pub": "07a37cbc142093c8b755dc1b10e86cb426374ad16aa853ed0bdfc0b2b86d1c7c",
    "desk_pub": "5869aff450549732cbaaed5e5df9b30a6da31cb0e5742bad5ad4a1a768f1a67b",
    "code": "161521",
    "wrap": "cb2d26dc7f22bac90b4680e35b9a4841fb012e23568ee96d36fa3f416c9fd7ab",
    "box": "00000000000000000000000095f150fb8f0a288c5583ec695c0c1955838121992776a0e1e3c7da7dceb36f2497fc3d353de3342e3e201e84b72611fd",  # noqa: E501
    "p2d": "d240dd20226332d6e241ca38f672a09786ab6612361444b78ccf7952b8fcd42a",
    "d2p": "ccdc4e1b66dbba4deb045a34873706a0487522221e97d0ac632b7bc1e98abf2f",
    "input_p2d": "5d13df4c9546f2aebf20acb2c47b9b7c0615a3eb1b589e926182be0871eeae5a",
    "media": "d3b6b09dc327b1ca2e1b774e483e3c8106ef157f7e4af76c2ec0c7b40ae10a76",
    "msg": "070707070707070707070707b2896c59b2083b8f1c37bd53bdd987faf1bb160f672607e59ba1d23773239149c2d2021d",
}


def test_handshake_vectors():
    pp, dp = e2ee.raw_pub(PHONE), e2ee.raw_pub(DESK)
    assert (pp.hex(), dp.hex()) == (V["phone_pub"], V["desk_pub"])
    shared = e2ee.x25519_shared(DESK, pp)
    assert shared == e2ee.x25519_shared(PHONE, dp)
    hk = e2ee.handshake_keys(shared, "dev-1", pp, dp)
    assert hk.code == V["code"] and hk.wrap_key.hex() == V["wrap"]
    box = e2ee.seal(hk.wrap_key, K, hk.transcript, nonce=bytes(12))
    assert box.hex() == V["box"]
    assert e2ee.unseal(hk.wrap_key, box, hk.transcript) == K


def test_device_key_derivations():
    dk = e2ee.DeviceKeys(K, "dev-1")
    assert (dk.p2d.hex(), dk.d2p.hex(), dk.input_p2d.hex(), dk.media_key) == \
        (V["p2d"], V["d2p"], V["input_p2d"], V["media"])
    box = e2ee.seal(dk.p2d, b'{"type":"chat.user"}', b"dev-1|p2d", nonce=bytes([7] * 12))
    assert box.hex() == V["msg"]


def test_swapped_key_changes_the_code():
    mitm = X25519PrivateKey.from_private_bytes(bytes(range(65, 97)))
    pp, dp, mp = e2ee.raw_pub(PHONE), e2ee.raw_pub(DESK), e2ee.raw_pub(mitm)
    phone_sees = e2ee.handshake_keys(e2ee.x25519_shared(PHONE, mp), "dev-1", pp, mp).code
    desk_sees = e2ee.handshake_keys(e2ee.x25519_shared(DESK, mp), "dev-1", mp, dp).code
    assert phone_sees != desk_sees


def test_roundtrip_replay_staleness_direction_and_tamper():
    dk_phone, dk_desk = e2ee.DeviceKeys(K, "dev-1"), e2ee.DeviceKeys(K, "dev-1")
    box = dk_phone.seal_json({"type": "chat.user", "payload": {"text": "hi"}}, "p2d")
    assert dk_desk.open_json(box, "p2d") == {"type": "chat.user", "payload": {"text": "hi"}}
    with pytest.raises(ValueError, match="replayed"):
        dk_desk.open_json(box, "p2d")
    with pytest.raises(ValueError, match="decrypt"):  # reflected back in the other direction
        dk_desk.open_json(dk_phone.seal_json({"type": "x"}, "p2d"), "d2p")
    with pytest.raises(ValueError, match="decrypt"):  # another laptop's key
        e2ee.DeviceKeys(bytes(32), "dev-1").open_json(dk_phone.seal_json({"type": "x"}, "p2d"), "p2d")
    raw = bytearray(e2ee.b64d(dk_phone.seal_json({"type": "x"}, "p2d")))
    raw[-1] ^= 1
    with pytest.raises(ValueError, match="decrypt"):
        dk_desk.open_json(e2ee.b64e(bytes(raw)), "p2d")
    old = e2ee.b64e(e2ee.seal(dk_phone.p2d, b'{"type":"x","_id":"a","_ts":%d}' % (int(time.time()) - 900),
                              b"dev-1|p2d"))
    with pytest.raises(ValueError, match="stale"):
        dk_desk.open_json(old, "p2d")
