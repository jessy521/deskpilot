"""End-to-end encryption between the phone and this laptop.

The backend (VM) and LiveKit only ever relay ciphertext; they never see keys.

Key setup (once per phone, while the user is at the Mac):
  phone → `e2ee.hello {pub}`            phone's X25519 public key
  laptop → `e2ee.offer {pub}`           a fresh X25519 public key for this handshake
  both compute the same 6-digit code from the shared secret. The laptop shows it in a dialog;
  the user clicks Allow only if the phone shows the same code (a swapped key changes the code).
  laptop → `e2ee.key {box}`             the device key K, sealed with a key only these two can derive
  (or `e2ee.denied`)

Afterwards every message is `e2ee.msg {c}` (AES-256-GCM, one key per direction), the live video
uses LiveKit frame encryption with a key derived from K, and take-over input is sealed the same way.
"""
from __future__ import annotations

import base64
import hashlib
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

PROTOCOL = b"deskpilot-e2ee-v1"
MAX_SKEW_S = 300  # reject messages older/newer than this (replay protection with the id cache)


def b64e(b: bytes) -> str:
    return base64.b64encode(b).decode()


def b64d(s: str) -> bytes:
    return base64.b64decode(s)


def hkdf(secret: bytes, info: str, salt: bytes = b"", length: int = 32) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt or None, info=info.encode()).derive(secret)


def seal(key: bytes, plaintext: bytes, aad: bytes, nonce: bytes | None = None) -> bytes:
    """nonce(12) || ciphertext || tag(16)"""
    nonce = nonce or os.urandom(12)
    return nonce + AESGCM(key).encrypt(nonce, plaintext, aad)


def unseal(key: bytes, box: bytes, aad: bytes) -> bytes:
    return AESGCM(key).decrypt(box[:12], box[12:], aad)


# ---------------- key setup ----------------

@dataclass
class HandshakeKeys:
    code: str        # 6 digits both screens show
    wrap_key: bytes  # seals the device key for this phone only
    transcript: bytes


def handshake_keys(shared: bytes, device_id: str, phone_pub: bytes, desk_pub: bytes) -> HandshakeKeys:
    transcript = PROTOCOL + b"|" + device_id.encode() + b"|" + phone_pub + desk_pub
    salt = hashlib.sha256(transcript).digest()
    code = int.from_bytes(hkdf(shared, "sas", salt, 4), "big") % 1_000_000
    return HandshakeKeys(f"{code:06d}", hkdf(shared, "wrap", salt), transcript)


def x25519_shared(private: X25519PrivateKey, peer_pub: bytes) -> bytes:
    return private.exchange(X25519PublicKey.from_public_bytes(peer_pub))


def raw_pub(private: X25519PrivateKey) -> bytes:
    return private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


# ---------------- session keys from the device key ----------------

class DeviceKeys:
    """Everything derived from the 32-byte device key K."""

    def __init__(self, device_key: bytes, device_id: str):
        self.device_id = device_id
        self.p2d = hkdf(device_key, "msg p2d")        # phone → desktop messages
        self.d2p = hkdf(device_key, "msg d2p")        # desktop → phone messages
        self.input_p2d = hkdf(device_key, "input p2d")
        self.input_d2p = hkdf(device_key, "input d2p")
        # LiveKit's Flutter SDK turns the shared key string into bytes with codeUnits, so use ASCII hex
        self.media_key = hkdf(device_key, "media").hex()
        self._seen: deque[str] = deque(maxlen=5000)
        self._seen_set: set[str] = set()

    def _aad(self, direction: str) -> bytes:
        return f"{self.device_id}|{direction}".encode()

    def seal_json(self, obj: dict, direction: str, *, input_channel: bool = False) -> str:
        key = self._key(direction, input_channel)
        body = {**obj, "_id": obj.get("_id") or uuid.uuid4().hex, "_ts": int(time.time())}
        return b64e(seal(key, json.dumps(body, separators=(",", ":")).encode(), self._aad(direction)))

    def open_json(self, box_b64: str, direction: str, *, input_channel: bool = False) -> dict:
        """Decrypt and check freshness/replay. Raises ValueError on anything wrong."""
        key = self._key(direction, input_channel)
        try:
            obj = json.loads(unseal(key, b64d(box_b64), self._aad(direction)))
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

    def _key(self, direction: str, input_channel: bool) -> bytes:
        if direction == "p2d":
            return self.input_p2d if input_channel else self.p2d
        return self.input_d2p if input_channel else self.d2p


# ---------------- storage (macOS Keychain via keyring) ----------------

KEY_NAME = "e2ee_device_key"


def load_device_key() -> bytes | None:
    import keyring

    v = keyring.get_password("deskpilot", KEY_NAME)
    return b64d(v) if v else None


def create_device_key() -> bytes:
    import keyring

    key = os.urandom(32)
    keyring.set_password("deskpilot", KEY_NAME, b64e(key))
    return key


def delete_device_key() -> None:
    import keyring

    try:
        keyring.delete_password("deskpilot", KEY_NAME)
    except keyring.errors.PasswordDeleteError:
        pass
