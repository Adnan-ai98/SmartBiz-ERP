"""
``@idempotent`` for DRF view methods that change money or stock.

How it works (API_DESIGN §3.6):

1. No ``Idempotency-Key`` header: the view runs normally. The documents' own
   state machines and unique indexes still stop double posting.
2. First request with a key: a row (org, user, key) is committed as
   ``in_progress`` *before* the view runs, then the view runs.
   - 2xx: the response is stored and the row becomes ``completed``.
   - anything else: the row is deleted. The failed request rolled back, so a
     retry with the same key is allowed to try again.
3. Same key again:
   - completed, same request: the stored response is replayed with the header
     ``Idempotent-Replayed: true``; nothing runs twice.
   - completed, different request body/path: 422 ``idempotency_key_reused``.
   - still in progress (a parallel double click): 409 ``request_in_progress``.

Keys expire after ``IDEMPOTENCY_TTL_HOURS`` (24h); an expired key is treated as new.
"""

from __future__ import annotations

import datetime as dt
import functools
import hashlib
import json
from collections.abc import Callable
from typing import Any

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.request import Request
from rest_framework.response import Response

from apps.core.exceptions import ApplicationError, BusinessRuleViolation

from .models import IdempotencyRecord

HEADER = "HTTP_IDEMPOTENCY_KEY"


class IdempotencyKeyReused(ApplicationError):
    status_code = 422
    code = "idempotency_key_reused"
    default_message = "This Idempotency-Key was already used for a different request."


class RequestInProgress(BusinessRuleViolation):
    code = "request_in_progress"
    default_message = "The same request is still being processed. Try again in a moment."


def _fingerprint(request: Request) -> str:
    try:
        body = json.dumps(request.data, sort_keys=True, default=str)
    except TypeError:  # pragma: no cover - multipart etc.
        body = ""
    raw = f"{request.method} {request.path} {body}"
    return hashlib.sha256(raw.encode()).hexdigest()


def _ttl() -> dt.timedelta:
    return dt.timedelta(hours=getattr(settings, "IDEMPOTENCY_TTL_HOURS", 24))


def idempotent(view_method: Callable[..., Response]) -> Callable[..., Response]:
    @functools.wraps(view_method)
    def wrapper(self: Any, request: Request, *args: Any, **kwargs: Any) -> Response:
        key = request.META.get(HEADER, "").strip()
        if not key:
            return view_method(self, request, *args, **kwargs)
        if len(key) > 255:
            raise ApplicationError(
                "Idempotency-Key is too long (max 255).", code="validation_error"
            )
        org = request.organization  # type: ignore[attr-defined]
        user: Any = request.user
        fp = _fingerprint(request)
        IdempotencyRecord.objects.filter(
            organization=org, user=user, key=key, created_at__lt=timezone.now() - _ttl()
        ).delete()
        try:
            with transaction.atomic():
                record = IdempotencyRecord.objects.create(
                    organization=org, user=user, key=key, fingerprint=fp
                )
        except IntegrityError:
            existing = IdempotencyRecord.objects.filter(
                organization=org, user=user, key=key
            ).first()
            if existing is None:  # pragma: no cover - deleted between the two queries
                raise RequestInProgress() from None
            if existing.fingerprint != fp:
                raise IdempotencyKeyReused() from None
            if existing.status != IdempotencyRecord.Status.COMPLETED:
                raise RequestInProgress() from None
            replay = Response(existing.response_body, status=existing.response_status)
            replay["Idempotent-Replayed"] = "true"
            return replay

        try:
            response = view_method(self, request, *args, **kwargs)
        except Exception:
            record.delete()
            raise
        if 200 <= response.status_code < 300:
            record.status = IdempotencyRecord.Status.COMPLETED
            record.response_status = response.status_code
            record.response_body = json.loads(json.dumps(response.data, default=str))
            record.save(update_fields=["status", "response_status", "response_body"])
        else:
            record.delete()
        return response

    return wrapper
