"""Envelope helpers, mirroring protocol/schemas/envelope.schema.json."""
from __future__ import annotations

import json
import time
import uuid
from typing import Any

VERSION = 1


def envelope(type_: str, payload: dict[str, Any] | None = None, session_id: str | None = None) -> str:
    env = {
        "v": VERSION,
        "type": type_,
        "id": str(uuid.uuid4()),
        "ts": int(time.time() * 1000),
        "payload": payload or {},
    }
    if session_id:
        env["session_id"] = session_id
    return json.dumps(env)


def parse(raw: str | bytes) -> dict[str, Any] | None:
    try:
        env = json.loads(raw)
    except (ValueError, TypeError):
        return None
    if not isinstance(env, dict) or env.get("v") != VERSION or "type" not in env:
        return None
    env.setdefault("payload", {})
    return env
