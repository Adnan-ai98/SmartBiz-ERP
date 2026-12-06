"""
Inbound API for n8n (AI_AND_N8N_INTEGRATION §B6).

``IntegrationAPIView`` is the base for every ``/integrations/n8n/*`` endpoint:

1. ``Authorization: Api-Key sbz_live_<prefix>_<secret>``: looked up by prefix,
   compared by SHA-256 hash in constant time; revoked, expired or IP-blocked
   keys are rejected. The key is bound to one organization.
2. The key must carry every permission code the endpoint declares.
3. 300 requests/minute per key.
4. POST requests must be signed (``X-SmartBiz-Timestamp`` + ``X-SmartBiz-Signature``
   over the raw body with the key's signing secret) and carry an
   ``Idempotency-Key``. Each POST is stored as an InboundEvent; a repeated key
   returns the original answer without running the action again.
"""

from __future__ import annotations

import hmac
from collections.abc import Callable
from typing import Any

from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle
from rest_framework.views import APIView

from apps.core.exceptions import ApplicationError, ValidationFailed

from . import crypto, signing
from .models import ApiKey, InboundEvent, InboundStatus
from .services import hash_key, parse_api_key


class ApiKeyPrincipal:
    """Stands in for request.user on API-key requests (never a real user)."""

    is_authenticated = True
    is_anonymous = False
    is_active = True
    pk = None
    id = None
    email = ""
    full_name = ""

    def __init__(self, key: ApiKey) -> None:
        self.key = key

    def __str__(self) -> str:
        return f"api-key:{self.key.prefix}"


def _client_ip(request: Any) -> str:
    return str(request.META.get("REMOTE_ADDR", ""))


class ApiKeyAuthentication(BaseAuthentication):
    keyword = "Api-Key"

    def authenticate(self, request: Request) -> tuple[Any, ApiKey] | None:
        header = request.headers.get("Authorization", "")
        if not header:
            return None
        parsed = parse_api_key(header)
        if parsed is None:
            raise AuthenticationFailed("Malformed API key.")
        prefix, full_key = parsed
        key = ApiKey.objects.select_related("organization").filter(prefix=prefix).first()
        if key is None or not hmac.compare_digest(key.key_hash, hash_key(full_key)):
            raise AuthenticationFailed("Invalid API key.")
        if key.revoked_at is not None:
            raise AuthenticationFailed("This API key was revoked.")
        if key.expires_at is not None and key.expires_at <= timezone.now():
            raise AuthenticationFailed("This API key has expired.")
        if key.organization.status != "active":
            raise AuthenticationFailed("Invalid API key.")
        if key.allowed_ips and _client_ip(request) not in key.allowed_ips:
            raise AuthenticationFailed("Requests from this address are not allowed.")
        ApiKey.objects.filter(pk=key.pk).update(last_used_at=timezone.now())
        return ApiKeyPrincipal(key), key

    def authenticate_header(self, request: Request) -> str:
        return self.keyword


class KeyHasPermissions(BasePermission):
    message = "This API key does not have the permission for this endpoint."

    def has_permission(self, request: Request, view: Any) -> bool:
        key = request.auth
        if not isinstance(key, ApiKey):
            return False
        required: dict[str, list[str]] = getattr(view, "required_permissions", {})
        method = (request.method or "").lower()
        if method not in required:
            return False  # fail closed
        return all(code in key.permission_codes for code in required[method])


class ApiKeyRateThrottle(SimpleRateThrottle):
    scope = "api_key"
    rate = "300/min"

    def get_cache_key(self, request: Request, view: Any) -> str | None:
        key = request.auth
        if not isinstance(key, ApiKey):
            return None
        return f"throttle_api_key_{key.pk}"


class BadSignature(ApplicationError):
    status_code = 401
    code = "bad_signature"
    default_message = "The request signature is missing, wrong or too old."


class IdempotencyKeyRequired(ApplicationError):
    status_code = 400
    code = "idempotency_key_required"
    default_message = "Send an Idempotency-Key header with every POST."


class InboundKeyReused(ApplicationError):
    """Same Idempotency-Key, different body: refuse rather than replay a different answer."""

    status_code = 422
    code = "idempotency_key_reused"
    default_message = "This Idempotency-Key was already used with a different request body."


class InboundInProgress(ApplicationError):
    status_code = 409
    code = "request_in_progress"
    default_message = "The same request is still being processed."


class IntegrationAPIView(APIView):
    authentication_classes = [ApiKeyAuthentication]
    permission_classes = [KeyHasPermissions]
    throttle_classes = [ApiKeyRateThrottle]
    required_permissions: dict[str, list[str]] = {}

    def api_key(self) -> ApiKey:
        key = self.request.auth
        assert isinstance(key, ApiKey)
        return key

    @property
    def organization(self) -> Any:
        return self.api_key().organization

    def run_action(self, request: Request, action: str, handler: Callable[[], Any]) -> Response:
        """Verify the signature, de-duplicate by Idempotency-Key, run ``handler``
        (which returns a JSON-able dict) and store its answer."""
        key = self.api_key()
        secret = crypto.decrypt(key.signing_secret_encrypted)
        if not signing.verify(
            secret,
            request.headers.get("X-SmartBiz-Timestamp"),
            request.body,
            request.headers.get("X-SmartBiz-Signature"),
        ):
            raise BadSignature()
        idem = request.headers.get("Idempotency-Key", "").strip()
        if not idem or len(idem) > 255:
            raise IdempotencyKeyRequired()
        payload = request.data if isinstance(request.data, dict) else {}
        try:
            with transaction.atomic():
                event = InboundEvent.objects.create(
                    organization=key.organization,
                    api_key=key,
                    idempotency_key=idem,
                    action=action,
                    payload=payload,
                )
        except IntegrityError:
            prior = InboundEvent.objects.get(
                organization=key.organization, source="n8n", idempotency_key=idem
            )
            if prior.action != action:
                raise ValidationFailed(
                    "This Idempotency-Key was used for a different action.",
                    code="idempotency_key_reused",
                ) from None
            if prior.status == InboundStatus.PROCESSED:
                if prior.payload != payload:
                    raise InboundKeyReused() from None
                resp = Response(prior.response_body, status=prior.response_status or 200)
                resp["Idempotent-Replayed"] = "true"
                return resp
            if prior.status == InboundStatus.RECEIVED:
                raise InboundInProgress() from None
            # rejected/failed earlier: allow a fresh attempt with the same key
            event = prior
            event.status = InboundStatus.RECEIVED
            event.error = ""
            event.payload = payload
            event.save(update_fields=["status", "error", "payload"])
        try:
            with transaction.atomic():
                body, code = handler()
                event.status = InboundStatus.PROCESSED
                event.response_status = code
                event.response_body = body
                event.processed_at = timezone.now()
                event.save()
        except ApplicationError as exc:
            InboundEvent.objects.filter(pk=event.pk).update(
                status=InboundStatus.REJECTED, error=str(exc.message)[:2000]
            )
            raise
        except Exception as exc:
            InboundEvent.objects.filter(pk=event.pk).update(
                status=InboundStatus.FAILED, error=f"{type(exc).__name__}"
            )
            raise
        return Response(body, status=code)


try:  # OpenAPI: document the API-key scheme for /integrations/n8n/*
    from drf_spectacular.extensions import OpenApiAuthenticationExtension

    class ApiKeyAuthenticationScheme(OpenApiAuthenticationExtension):  # type: ignore[no-untyped-call]
        target_class = "apps.automation.inbound.ApiKeyAuthentication"
        name = "ApiKeyAuth"

        def get_security_definition(self, auto_schema: Any) -> dict[str, str]:
            return {
                "type": "apiKey",
                "in": "header",
                "name": "Authorization",
                "description": "Api-Key sbz_live_<prefix>_<secret>",
            }

except ImportError:  # pragma: no cover
    pass
