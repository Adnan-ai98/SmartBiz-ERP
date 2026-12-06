"""Encrypt secrets at rest (webhook and API-key signing secrets) with Fernet.

The key comes from ``FIELD_ENCRYPTION_KEY`` (a urlsafe base64 32-byte key). In
development, when it isn't set, a key is derived from SECRET_KEY so the app runs
without extra setup; production must set its own (see .env.example)."""

from __future__ import annotations

import base64
import hashlib
import secrets

from cryptography.fernet import Fernet
from django.conf import settings


def _fernet() -> Fernet:
    key = (
        getattr(settings, "FIELD_ENCRYPTION_KEY", "")
        or base64.urlsafe_b64encode(hashlib.sha256(settings.SECRET_KEY.encode()).digest()).decode()
    )
    return Fernet(key.encode() if isinstance(key, str) else key)


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(token: str) -> str:
    return _fernet().decrypt(token.encode()).decode()


def new_secret(prefix: str = "whsec_") -> str:
    return prefix + secrets.token_urlsafe(32)
