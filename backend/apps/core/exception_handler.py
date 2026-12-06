"""
One place that converts every error into the API error envelope:

    {"error": {"code", "message", "details", "field_errors", "request_id"}}
"""

from __future__ import annotations

import logging
from typing import Any

from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import Http404
from rest_framework import exceptions as drf_exc
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_default_handler

from .exceptions import ApplicationError
from .middleware import get_request_id

logger = logging.getLogger("smartbiz.api")

_DRF_CODE_MAP: dict[type[Exception], str] = {
    drf_exc.ValidationError: "validation_error",
    drf_exc.ParseError: "parse_error",
    drf_exc.NotAuthenticated: "not_authenticated",
    drf_exc.AuthenticationFailed: "authentication_failed",
    drf_exc.PermissionDenied: "permission_denied",
    drf_exc.NotFound: "not_found",
    drf_exc.MethodNotAllowed: "method_not_allowed",
    drf_exc.Throttled: "throttled",
    drf_exc.UnsupportedMediaType: "unsupported_media_type",
}


def _envelope(
    code: str,
    message: str,
    *,
    details: dict[str, Any] | None = None,
    field_errors: dict[str, list[str]] | None = None,
) -> dict[str, Any]:
    return {
        "error": {
            "code": code,
            "message": message,
            "details": details or {},
            "field_errors": field_errors or {},
            "request_id": get_request_id(),
        }
    }


def _flatten_field_errors(data: Any, prefix: str = "") -> dict[str, list[str]]:
    """Turn DRF's nested error dict into {"lines[0].quantity": ["..."]}."""
    out: dict[str, list[str]] = {}
    if isinstance(data, dict):
        for key, value in data.items():
            name = f"{prefix}.{key}" if prefix else str(key)
            out.update(_flatten_field_errors(value, name))
    elif isinstance(data, list):
        if all(not isinstance(v, dict | list) for v in data):
            out[prefix or "non_field_errors"] = [str(v) for v in data]
        else:
            for i, value in enumerate(data):
                out.update(_flatten_field_errors(value, f"{prefix}[{i}]"))
    else:
        out[prefix or "non_field_errors"] = [str(data)]
    return out


def api_exception_handler(exc: Exception, context: dict[str, Any]) -> Response | None:
    if isinstance(exc, ApplicationError):
        return Response(
            _envelope(exc.code, exc.message, details=exc.details, field_errors=exc.field_errors),
            status=exc.status_code,
        )

    if isinstance(exc, DjangoValidationError):
        exc = drf_exc.ValidationError(
            exc.message_dict if hasattr(exc, "error_dict") else exc.messages
        )
    elif isinstance(exc, Http404):
        exc = drf_exc.NotFound()
    elif isinstance(exc, DjangoPermissionDenied):
        exc = drf_exc.PermissionDenied()

    response = drf_default_handler(exc, context)
    if response is None:
        # Unexpected error: log with stack trace, but never leak it to clients.
        logger.exception("Unhandled API error", exc_info=exc)
        return Response(_envelope("internal_error", "An unexpected error occurred."), status=500)

    assert isinstance(exc, drf_exc.APIException)
    code = next(
        (c for cls, c in _DRF_CODE_MAP.items() if isinstance(exc, cls)),
        getattr(exc, "default_code", "error"),
    )
    if isinstance(exc, drf_exc.AuthenticationFailed) and "token_not_valid" in str(
        getattr(exc, "detail", "")
    ):
        code = "token_expired"
    field_errors: dict[str, list[str]] = {}
    details: dict[str, Any] = {}
    if isinstance(exc, drf_exc.ValidationError):
        field_errors = _flatten_field_errors(exc.detail)
        message = "Some fields are invalid."
    else:
        detail: Any = exc.detail
        message = str(detail.get("detail", detail)) if isinstance(detail, dict) else str(detail)
        wait = getattr(exc, "wait", None)
        if isinstance(exc, drf_exc.Throttled) and wait is not None:
            details["retry_after_seconds"] = int(wait)
    response.data = _envelope(code, message, details=details, field_errors=field_errors)
    return response
