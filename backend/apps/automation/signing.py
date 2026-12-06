"""HMAC signatures for webhooks and inbound calls (AI_AND_N8N_INTEGRATION §B4, §B6).

    X-SmartBiz-Signature: v1=hex(HMAC_SHA256(secret, "{timestamp}.{raw_body}"))

Several ``v1=`` values may be sent, comma-separated (during a secret rotation);
a receiver accepts the request when any of them matches.
"""

from __future__ import annotations

import hashlib
import hmac
import time

TOLERANCE_SECONDS = 300


def sign(secret: str, timestamp: int | str, body: bytes) -> str:
    mac = hmac.new(secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256)
    return "v1=" + mac.hexdigest()


def signature_header(secrets: list[str], timestamp: int, body: bytes) -> str:
    return ",".join(sign(s, timestamp, body) for s in secrets)


def verify(
    secret: str,
    timestamp: str | None,
    body: bytes,
    header: str | None,
    *,
    now: float | None = None,
    tolerance: int = TOLERANCE_SECONDS,
) -> bool:
    """Constant-time check of a signature header; rejects old or future timestamps."""
    if not timestamp or not header:
        return False
    try:
        ts = int(timestamp)
    except ValueError:
        return False
    current = time.time() if now is None else now
    if abs(current - ts) > tolerance:
        return False
    expected = sign(secret, ts, body)
    return any(hmac.compare_digest(expected, part.strip()) for part in header.split(","))
