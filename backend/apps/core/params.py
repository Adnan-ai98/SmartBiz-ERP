"""Query-string helpers shared by report endpoints."""

from __future__ import annotations

import datetime as dt
from typing import Any

from django.utils.dateparse import parse_date

from .exceptions import ValidationFailed


def date_param(request: Any, name: str) -> dt.date | None:
    raw = request.query_params.get(name)
    if not raw:
        return None
    d = parse_date(raw)
    if d is None:
        raise ValidationFailed(field_errors={name: ["Use YYYY-MM-DD."]})
    return d


def date_range(request: Any, default_from: dt.date, default_to: dt.date) -> tuple[dt.date, dt.date]:
    date_from = date_param(request, "from") or default_from
    date_to = date_param(request, "to") or default_to
    if date_from > date_to:
        raise ValidationFailed(field_errors={"from": ["Must be on or before 'to'."]})
    if (date_to - date_from).days > 731:
        raise ValidationFailed(field_errors={"from": ["The range can be at most two years."]})
    return date_from, date_to
