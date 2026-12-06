"""
Request-id middleware.

Every request gets a correlation id (taken from an incoming X-Request-ID header
if it looks safe, otherwise generated). It is echoed back in the response,
attached to every log line, and included in error bodies, so a user can quote
it and we can find the exact log lines.
"""

from __future__ import annotations

import contextvars
import re
import uuid
from collections.abc import Callable

from django.http import HttpRequest, HttpResponse

_request_id: contextvars.ContextVar[str | None] = contextvars.ContextVar("request_id", default=None)
_client_meta: contextvars.ContextVar[dict[str, str | None] | None] = contextvars.ContextVar(
    "client_meta", default=None
)
_SAFE_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")


def get_request_id() -> str | None:
    return _request_id.get()


def get_client_meta() -> dict[str, str | None]:
    """IP address and user agent of the current request (empty outside requests).

    The audit log reads this so services don't need the request object.
    """
    return _client_meta.get() or {"ip_address": None, "user_agent": None}


def _client_ip(request: HttpRequest) -> str | None:
    # Behind a trusted proxy (production) the real client is the first
    # X-Forwarded-For entry; locally it is REMOTE_ADDR.
    from django.conf import settings

    if getattr(settings, "USE_X_FORWARDED_FOR", False):
        fwd = request.headers.get("X-Forwarded-For", "")
        if fwd:
            return fwd.split(",")[0].strip() or None
    return request.META.get("REMOTE_ADDR") or None


class RequestIdMiddleware:
    header = "X-Request-ID"

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        incoming = request.headers.get(self.header, "")
        rid = incoming if _SAFE_ID.match(incoming) else uuid.uuid4().hex
        token = _request_id.set(rid)
        meta_token = _client_meta.set(
            {
                "ip_address": _client_ip(request),
                "user_agent": request.headers.get("User-Agent", "")[:500] or None,
            }
        )
        request.request_id = rid  # type: ignore[attr-defined]
        try:
            response = self.get_response(request)
        finally:
            _request_id.reset(token)
            _client_meta.reset(meta_token)
        response[self.header] = rid
        return response


class SecurityHeadersMiddleware:
    """Headers Django doesn't set by itself (NFR-02, SYSTEM_ARCHITECTURE §9).

    API responses are data, never pages, so they get the strictest CSP: nothing
    may load and nothing may frame them. The admin and the API docs page are
    HTML that loads its own scripts and styles, so they keep a same-origin CSP.
    """

    API_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
    PAGE_CSP = (
        "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
        "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
        "style-src-elem 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
        "frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
    )
    PERMISSIONS = "camera=(), microphone=(), geolocation=(), payment=(), usb=()"

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        response = self.get_response(request)
        html = response.get("Content-Type", "").startswith("text/html")
        response.setdefault("Content-Security-Policy", self.PAGE_CSP if html else self.API_CSP)
        response.setdefault("Permissions-Policy", self.PERMISSIONS)
        response.setdefault("Cross-Origin-Resource-Policy", "same-site")
        if request.path.startswith("/api/") and not html:
            # Business data must never sit in shared caches.
            response.setdefault("Cache-Control", "no-store")
        return response
