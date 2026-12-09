"""End-to-end encryption between this laptop and each paired phone.

The backend and LiveKit relay only ciphertext and never hold a key.

Pairing (QR code, see `pair.py`):
  The laptop has a long-term X25519 identity. Its QR code carries the offer id, a claim token (for
  the backend), a 16-byte pairing secret `s` and the laptop's public key — `s` and the key never go
  through the backend. The phone derives the pair key from X25519(phone, laptop) and `s`, and proves
  its public key to the laptop with HMAC(s, transcript). So a phone and laptop share a key from the
  very first message, and the backend can't insert itself (it knows neither `s` nor either private key).

Each phone gets its own pair key. Messages are `e2ee.msg {from|to: phone_id, c}` sealed with
AES-256-GCM, one key per direction, with the device id, phone id and direction as associated data
and a random id + timestamp inside (replay/staleness checks). Live video uses a fresh random key per
streaming session, sent to each phone over its own channel.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
import uuid
from collections import deque
from dataclasses import dataclass

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

PAIR_PROTOCOL = b"deskpilot-pair-v1"
MAX_SKEW_S = 300  # reject messages older/newer than this (replay protection with the id cache)


def b64e(b: bytes) -> str:
    return base64.b64encode(b).decode()


def b64d(s: str) -> bytes:
    return base64.b64decode(s)


def b64ue(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def b64ud(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def hkdf(secret: bytes, info: str, salt: bytes = b"", length: int = 32) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt or None, info=info.encode()).derive(secret)


def seal(key: bytes, plaintext: bytes, aad: bytes, nonce: bytes | None = None) -> bytes:
    """nonce(12) || ciphertext || tag(16)"""
    nonce = nonce or os.urandom(12)
    return nonce + AESGCM(key).encrypt(nonce, plaintext, aad)


def unseal(key: bytes, box: bytes, aad: bytes) -> bytes:
    return AESGCM(key).decrypt(box[:12], box[12:], aad)


def raw_pub(private: X25519PrivateKey) -> bytes:
    return private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def raw_priv(private: X25519PrivateKey) -> bytes:
    return private.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw,
                                 serialization.NoEncryption())


def x25519_shared(private: X25519PrivateKey, peer_pub: bytes) -> bytes:
    return private.exchange(X25519PublicKey.from_public_bytes(peer_pub))


def phone_id(phone_pub: bytes) -> str:
    """Short stable id for a phone, derived from its public key."""
    return b64ue(hashlib.sha256(phone_pub).digest())[:16]


# ---------------- pairing ----------------

def transcript(offer_id: str, laptop_pub: bytes, phone_pub: bytes) -> bytes:
    return PAIR_PROTOCOL + b"|" + offer_id.encode() + b"|" + laptop_pub + phone_pub


def claim_mac(secret: bytes, offer_id: str, laptop_pub: bytes, phone_pub: bytes) -> bytes:
    """The phone's proof (made with the QR's secret) that this public key is really the phone's."""
    return hmac.new(secret, b"claim|" + transcript(offer_id, laptop_pub, phone_pub), hashlib.sha256).digest()


def intro_mac(secret: bytes, request_id: str, laptop_pub: bytes, browser_pub: bytes) -> bytes:
    """The computer's proof, for a browser the phone added (made with the browser's QR secret, which reached
    this computer only through the phone's encrypted channel): this public key is really this computer's."""
    return hmac.new(secret, b"intro|" + transcript(request_id, laptop_pub, browser_pub), hashlib.sha256).digest()


def pair_key(shared: bytes, secret: bytes, offer_id: str, laptop_pub: bytes, phone_pub: bytes) -> bytes:
    salt = hashlib.sha256(transcript(offer_id, laptop_pub, phone_pub)).digest()
    return hkdf(shared + secret, "pair key", salt)


# ---------------- per-phone channel ----------------

class PairKeys:
    """Everything derived from one phone's 32-byte pair key."""

    def __init__(self, key: bytes, device_id: str, pid: str):
        self.device_id, self.phone_id = device_id, pid
        self.p2d = hkdf(key, "msg p2d")        # phone → laptop messages
        self.d2p = hkdf(key, "msg d2p")        # laptop → phone messages
        self.input_p2d = hkdf(key, "input p2d")
        self.input_d2p = hkdf(key, "input d2p")
        self._seen: deque[str] = deque(maxlen=5000)
        self._seen_set: set[str] = set()

    def _aad(self, direction: str) -> bytes:
        return f"{self.device_id}|{self.phone_id}|{direction}".encode()

    def _key(self, direction: str, input_channel: bool) -> bytes:
        if direction == "p2d":
            return self.input_p2d if input_channel else self.p2d
        return self.input_d2p if input_channel else self.d2p

    def seal_json(self, obj: dict, direction: str, *, input_channel: bool = False) -> str:
        body = {**obj, "_id": uuid.uuid4().hex, "_ts": int(time.time())}
        return b64e(seal(self._key(direction, input_channel), json.dumps(body, separators=(",", ":")).encode(),
                         self._aad(direction)))

    def open_json(self, box_b64: str, direction: str, *, input_channel: bool = False) -> dict:
        """Decrypt and check freshness/replay. Raises ValueError on anything wrong."""
        try:
            obj = json.loads(unseal(self._key(direction, input_channel), b64d(box_b64), self._aad(direction)))
        except Exception as e:  # bad base64, wrong key, tampered, not JSON
            raise ValueError("cannot decrypt") from e
        ts, mid = obj.pop("_ts", 0), obj.pop("_id", "")
        if abs(time.time() - ts) > MAX_SKEW_S:
            raise ValueError("stale message")
        if mid in self._seen_set:
            raise ValueError("replayed message")
        if len(self._seen) == self._seen.maxlen:
            self._seen_set.discard(self._seen[0])
        self._seen.append(mid)
        self._seen_set.add(mid)
        return obj


# ---------------- storage (macOS Keychain via keyring) ----------------

IDENTITY = "laptop_identity_v1"
PHONES = "paired_phones_v1"


def load_identity(create: bool = True) -> X25519PrivateKey | None:
    import keyring

    v = keyring.get_password("deskpilot", IDENTITY)
    if v:
        return X25519PrivateKey.from_private_bytes(b64d(v))
    if not create:
        return None
    priv = X25519PrivateKey.generate()
    keyring.set_password("deskpilot", IDENTITY, b64e(raw_priv(priv)))
    return priv


@dataclass
class Phone:
    id: str
    name: str
    pub: str      # base64
    key: str      # base64 pair key
    added: int
    kind: str = "phone"  # "phone" (the Lapwing app), "browser" (the web app at <server>/app) or "guest" (invites)
    invite: str = ""     # guests: the invite they came in on (messages to them carry it, see SecureLink.send)
    expires: int = 0     # guests: unix seconds when the invite ends
    added_by: str = ""       # browsers a phone added: that phone's id...
    added_by_name: str = ""  # ...and its name then


def load_phones() -> dict[str, Phone]:
    import keyring

    v = keyring.get_password("deskpilot", PHONES)
    if not v:
        return {}
    return {pid: Phone(**p) for pid, p in json.loads(v).items()}


def save_phones(phones: dict[str, Phone]) -> None:
    import keyring

    keyring.set_password("deskpilot", PHONES, json.dumps({pid: p.__dict__ for pid, p in phones.items()}))


def forget_all() -> None:
    import keyring

    for name in (IDENTITY, PHONES, "device_token", "e2ee_device_key"):
        try:
            keyring.delete_password("deskpilot", name)
        except keyring.errors.PasswordDeleteError:
            pass
