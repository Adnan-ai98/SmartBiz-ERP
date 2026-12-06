"""Validators for per-organization settings. Nothing here is country-specific."""

from __future__ import annotations

import re
import zoneinfo
from functools import lru_cache

from django.core.exceptions import ValidationError

_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
# BCP 47 language tag, simplified: language[-Script][-REGION], e.g. en, en-PK, ur-PK, zh-Hant-TW
_LOCALE_RE = re.compile(r"^[a-z]{2,3}(-[A-Z][a-z]{3})?(-([A-Z]{2}|[0-9]{3}))?$")


def validate_currency_code(value: str) -> None:
    """ISO 4217 alphabetic code shape (three upper-case letters), e.g. PKR, USD, EUR.

    The frontend offers the real list from the browser's Intl API; the backend
    only enforces the shape so new codes never need a code change.
    """
    if not _CURRENCY_RE.match(value or ""):
        raise ValidationError(f"'{value}' is not an ISO 4217 currency code (e.g. PKR, USD).")


def validate_locale(value: str) -> None:
    if not _LOCALE_RE.match(value or ""):
        raise ValidationError(f"'{value}' is not a valid locale tag (e.g. en-PK, en-US).")


@lru_cache(maxsize=1)
def _timezones() -> frozenset[str]:
    return frozenset(zoneinfo.available_timezones())


def validate_timezone(value: str) -> None:
    if value not in _timezones():
        raise ValidationError(f"'{value}' is not an IANA timezone (e.g. Asia/Karachi).")


def validate_month(value: int) -> None:
    if not 1 <= int(value) <= 12:
        raise ValidationError("Month must be between 1 and 12.")
