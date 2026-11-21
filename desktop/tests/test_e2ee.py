"""Pairing + channel crypto. The same vectors are checked in mobile/test/e2ee_test.dart: both must agree."""
import time

import pytest
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from deskpilot_agent import e2ee

LAPTOP = X25519PrivateKey.from_private_bytes(bytes(range(1, 33)))
PHONE = X25519PrivateKey.from_private_bytes(bytes(range(33, 65)))
SECRET = bytes(range(200, 216))
OFFER = "offer-1"

V = {
    "laptop_pub": "07a37cbc142093c8b755dc1b10e86cb426374ad16aa853ed0bdfc0b2b86d1c7c",
    "phone_pub": "5869aff450549732cbaaed5e5df9b30a6da31cb0e5742bad5ad4a1a768f1a67b",
    "phone_id": "RFcTR5RVkYIiZ1Tp",
    "K": "d05b9047fb929d09a1e68c3c45c84cd5e8f248dc8b64ca661738141247618e29",
    "mac": "14abd6c0ad82959d1eaf829891fc004ea844b34fcac4d557b50cc71889703f14",
    "p2d": "8eb3397f96c729d5f8c45cec1474d890a7eecc0fe55188d0837455572504d6ee",
    "d2p": "90187b05e2a8899b9e0898e1477dbc0bde3ed30af83e811382da99288c511426",
    "input_p2d": "4379f7727302ecf94761fb0db91a0287e5aaadbcf188f1ad681013470755f4f3",
    "input_d2p": "e386acf1e67f14e914aea11877155be1e66c0bd8a02b88bc1f34722e83a6739b",
    "box": "070707070707070707070707cd103736e9494f8d5b2ac6b48085de39d2b769814ac8fc051137d50817294be98c0910d6",
}


def keys():
    lp, pp = e2ee.raw_pub(LAPTOP), e2ee.raw_pub(PHONE)
    return lp, pp, e2ee.pair_key(e2ee.x25519_shared(PHONE, lp), SECRET, OFFER, lp, pp)


def test_pairing_vectors_and_both_sides_agree():
    lp, pp, k = keys()
    assert (lp.hex(), pp.hex(), e2ee.phone_id(pp)) == (V["laptop_pub"], V["phone_pub"], V["phone_id"])
    assert k.hex() == V["K"]
    laptop_side = e2ee.pair_key(e2ee.x25519_shared(LAPTOP, pp), SECRET, OFFER, lp, pp)
    assert laptop_side == k
    assert e2ee.claim_mac(SECRET, OFFER, lp, pp).hex() == V["mac"]


def test_channel_vectors():
    _, pp, k = keys()
    pk = e2ee.PairKeys(k, "dev-1", e2ee.phone_id(pp))
    assert (pk.p2d.hex(), pk.d2p.hex(), pk.input_p2d.hex(), pk.input_d2p.hex()) == \
        (V["p2d"], V["d2p"], V["input_p2d"], V["input_d2p"])
    box = e2ee.seal(pk.p2d, b'{"type":"chat.user"}', f"dev-1|{e2ee.phone_id(pp)}|p2d".encode(), nonce=bytes([7] * 12))
    assert box.hex() == V["box"]


def test_backend_cannot_substitute_the_phone_key():
    lp, pp, _ = keys()
    mitm = e2ee.raw_pub(X25519PrivateKey.generate())
    good_mac = e2ee.claim_mac(SECRET, OFFER, lp, pp)
    # without the QR secret, a swapped key can't come with a valid MAC
    assert e2ee.claim_mac(b"\x00" * 16, OFFER, lp, mitm) != good_mac
    assert e2ee.claim_mac(SECRET, OFFER, lp, mitm) != good_mac  # and the MAC is bound to the key


def test_roundtrip_replay_staleness_direction_other_phone_and_tamper():
    _, pp, k = keys()
    pid = e2ee.phone_id(pp)
    phone, laptop = e2ee.PairKeys(k, "dev-1", pid), e2ee.PairKeys(k, "dev-1", pid)
    box = phone.seal_json({"type": "chat.user", "payload": {"text": "hi"}}, "p2d")
    assert laptop.open_json(box, "p2d") == {"type": "chat.user", "payload": {"text": "hi"}}
    with pytest.raises(ValueError, match="replayed"):
        laptop.open_json(box, "p2d")
    with pytest.raises(ValueError, match="decrypt"):  # reflected back
        laptop.open_json(phone.seal_json({"type": "x"}, "p2d"), "d2p")
    with pytest.raises(ValueError, match="decrypt"):  # same key, claimed to be another phone
        e2ee.PairKeys(k, "dev-1", "otherphone").open_json(phone.seal_json({"type": "x"}, "p2d"), "p2d")
    raw = bytearray(e2ee.b64d(phone.seal_json({"type": "x"}, "p2d")))
    raw[-1] ^= 1
    with pytest.raises(ValueError, match="decrypt"):
        laptop.open_json(e2ee.b64e(bytes(raw)), "p2d")
    old = e2ee.b64e(e2ee.seal(phone.p2d, b'{"type":"x","_id":"a","_ts":%d}' % (int(time.time()) - 900),
                              f"dev-1|{pid}|p2d".encode()))
    with pytest.raises(ValueError, match="stale"):
        laptop.open_json(old, "p2d")
