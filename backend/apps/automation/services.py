"""
Automation services.

- ``emit_event()``: record a domain event in the outbox, in the caller's transaction.
- Outbound: dispatch outbox events to webhook subscriptions and deliver them
  signed, with exponential backoff and a dead-letter state.
- Inbound: API keys for n8n (hashed, least privilege, revocable).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import random
import secrets
import time
from typing import TYPE_CHECKING, Any

import httpx
from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.audit.services import _jsonable, record
from apps.core.exceptions import BusinessRuleViolation, NotFound, ValidationFailed

from . import crypto, signing
from .catalogue import EVENT_TYPES
from .models import (
    ApiKey,
    DeliveryStatus,
    OutboxEvent,
    OutboxStatus,
    WebhookDelivery,
    WebhookSubscription,
)

if TYPE_CHECKING:
    from apps.accounts.models import User
    from apps.organizations.models import Organization

log = logging.getLogger(__name__)

# 30s, 2m, 10m, 30m, 1h, 3h, 6h, 12h: eight attempts, about a day in total.
BACKOFF_SECONDS = (30, 120, 600, 1800, 3600, 10800, 21600, 43200)
MAX_ATTEMPTS = len(BACKOFF_SECONDS)
TIMEOUT_SECONDS = 10.0
ROTATION_GRACE = dt.timedelta(hours=24)
SENDING_LEASE = dt.timedelta(minutes=5)


# ------------------------------------------------------------------ outbox
def emit_event(
    *, organization: Any, event_type: str, payload: dict[str, Any], version: int = 1
) -> OutboxEvent:
    event = OutboxEvent.objects.create(
        organization_id=getattr(organization, "pk", organization),
        event_type=event_type,
        event_version=version,
        payload=_jsonable(payload),
    )
    if getattr(settings, "AUTOMATION_DISPATCH_ON_COMMIT", False):
        transaction.on_commit(_kick_dispatcher)
    return event


def _kick_dispatcher() -> None:
    """Start dispatching right after commit; the periodic dispatcher is the safety net."""
    try:
        from .tasks import dispatch_outbox

        dispatch_outbox.delay()
    except Exception:  # broker down: beat will pick the event up later
        log.warning("automation.dispatch_kick_failed", exc_info=True)


def envelope(event: OutboxEvent) -> dict[str, Any]:
    org = event.organization
    data = dict(event.payload)
    data.setdefault("currency", org.base_currency)
    data.setdefault("locale", org.locale)
    return {
        "event_id": str(event.pk),
        "event_type": event.event_type,
        "event_version": event.event_version,
        "occurred_at": event.occurred_at.astimezone(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "organization": {"id": str(org.pk), "name": org.name},
        "data": data,
    }


def body_bytes(event: OutboxEvent) -> bytes:
    return json.dumps(envelope(event), separators=(",", ":"), sort_keys=True).encode()


def dispatch_outbox(*, batch: int = 200) -> list[str]:
    """Turn pending events into deliveries (one per matching active subscription).
    Safe to run concurrently (SKIP LOCKED) and repeatedly (unique per
    subscription+event). Returns the ids of deliveries ready to send."""
    ready: list[str] = []
    with transaction.atomic():
        events = list(
            OutboxEvent.objects.select_for_update(skip_locked=True)
            .filter(status=OutboxStatus.PENDING)
            .order_by("occurred_at")[:batch]
        )
        subs_by_org: dict[Any, list[WebhookSubscription]] = {}
        now = timezone.now()
        for ev in events:
            subs = subs_by_org.get(ev.organization_id)
            if subs is None:
                subs = list(
                    WebhookSubscription.objects.filter(
                        organization_id=ev.organization_id, is_active=True
                    )
                )
                subs_by_org[ev.organization_id] = subs
            for sub in subs:
                if not sub.matches(ev.event_type) or ev.event_type == "automation.test":
                    continue
                delivery, created = WebhookDelivery.objects.get_or_create(
                    subscription=sub,
                    event=ev,
                    defaults={"organization_id": ev.organization_id, "next_attempt_at": now},
                )
                if created:
                    ready.append(str(delivery.pk))
            ev.status = OutboxStatus.DISPATCHED
            ev.dispatched_at = now
            ev.save(update_fields=["status", "dispatched_at"])
    return ready


def _claim(delivery_id: Any, *, force: bool = False) -> WebhookDelivery | None:
    """Lock the delivery briefly, check it is due, count the attempt and set a
    lease so the retry scheduler won't send it twice while the request runs."""
    now = timezone.now()
    with transaction.atomic():
        d = (
            WebhookDelivery.objects.select_for_update()
            .select_related("subscription", "event__organization")
            .filter(pk=delivery_id)
            .first()
        )
        if d is None or d.status in (DeliveryStatus.SUCCEEDED, DeliveryStatus.DEAD):
            return None
        if not force and d.next_attempt_at and d.next_attempt_at > now:
            return None
        if not d.subscription.is_active:
            d.status = DeliveryStatus.DEAD
            d.last_error = "Subscription is disabled."
            d.save(update_fields=["status", "last_error"])
            return None
        d.attempt_count += 1
        d.last_attempt_at = now
        d.next_attempt_at = now + SENDING_LEASE
        d.save(update_fields=["attempt_count", "last_attempt_at", "next_attempt_at"])
        return d


def _secrets_for(sub: WebhookSubscription) -> list[str]:
    out = [crypto.decrypt(sub.secret_encrypted)]
    if (
        sub.previous_secret_encrypted
        and sub.secret_rotated_at
        and timezone.now() - sub.secret_rotated_at < ROTATION_GRACE
    ):
        out.append(crypto.decrypt(sub.previous_secret_encrypted))
    return out


def build_request(sub: WebhookSubscription, event: OutboxEvent) -> tuple[bytes, dict[str, str]]:
    body = body_bytes(event)
    ts = int(time.time())
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "SmartBiz-Webhooks/1",
        "X-SmartBiz-Event": event.event_type,
        "X-SmartBiz-Event-Id": str(event.pk),
        "X-SmartBiz-Timestamp": str(ts),
        "X-SmartBiz-Signature": signing.signature_header(_secrets_for(sub), ts, body),
    }
    return body, headers


def deliver(delivery_id: Any, *, force: bool = False) -> WebhookDelivery | None:
    """Send one delivery attempt and record the outcome."""
    d = _claim(delivery_id, force=force)
    if d is None:
        return None
    sub, event = d.subscription, d.event
    body, headers = build_request(sub, event)
    started = time.monotonic()
    code: int | None = None
    error = ""
    try:
        with httpx.Client(timeout=TIMEOUT_SECONDS, follow_redirects=False) as client:
            resp = client.post(sub.target_url, content=body, headers=headers)
        code = resp.status_code
        if not 200 <= code < 300:
            error = resp.text[:500]
    except httpx.HTTPError as exc:
        error = f"{type(exc).__name__}: {exc}"[:500]
    duration = int((time.monotonic() - started) * 1000)
    return _record_attempt(d.pk, code, error, duration)


@transaction.atomic
def _record_attempt(
    delivery_id: Any, code: int | None, error: str, duration_ms: int
) -> WebhookDelivery:
    d = (
        WebhookDelivery.objects.select_for_update()
        .select_related("subscription")
        .get(pk=delivery_id)
    )
    now = timezone.now()
    d.last_status_code = code
    d.last_error = error
    d.last_duration_ms = duration_ms
    if code is not None and 200 <= code < 300:
        d.status = DeliveryStatus.SUCCEEDED
        d.succeeded_at = now
        d.next_attempt_at = None
    elif code == 410:  # receiver says the endpoint is gone for good
        d.status = DeliveryStatus.DEAD
        d.next_attempt_at = None
        sub = d.subscription
        sub.is_active = False
        sub.disabled_reason = "Receiver answered 410 Gone."
        sub.save(update_fields=["is_active", "disabled_reason", "updated_at"])
    elif code == 400 or d.attempt_count >= MAX_ATTEMPTS:  # bad payload, or out of retries
        d.status = DeliveryStatus.DEAD
        d.next_attempt_at = None
    else:
        delay = BACKOFF_SECONDS[d.attempt_count - 1]
        jitter = random.uniform(0, delay * 0.1)  # noqa: S311 - spreading retries, not security
        d.status = DeliveryStatus.RETRYING
        d.next_attempt_at = now + dt.timedelta(seconds=delay + jitter)
    d.save()
    return d


def due_deliveries(limit: int = 500) -> list[str]:
    return [
        str(pk)
        for pk in WebhookDelivery.objects.filter(
            status__in=[DeliveryStatus.PENDING, DeliveryStatus.RETRYING],
            next_attempt_at__lte=timezone.now(),
        )
        .order_by("next_attempt_at")
        .values_list("pk", flat=True)[:limit]
    ]


@transaction.atomic
def retry_delivery(*, organization: Organization, actor: User, delivery_id: Any) -> WebhookDelivery:
    """Manual retry from the admin UI: a dead (or retrying) delivery starts over."""
    d = (
        WebhookDelivery.objects.select_for_update()
        .filter(organization=organization, pk=delivery_id)
        .first()
    )
    if d is None:
        raise NotFound("Delivery not found.")
    if d.status == DeliveryStatus.SUCCEEDED:
        raise BusinessRuleViolation("This delivery already succeeded.", code="already_delivered")
    if not d.subscription.is_active:
        raise BusinessRuleViolation(
            "The subscription is disabled. Enable it first.", code="subscription_disabled"
        )
    d.status = DeliveryStatus.PENDING
    d.attempt_count = 0
    d.next_attempt_at = timezone.now()
    d.save()
    _audit(organization, actor, "delivery_retried", d, str(d.pk))
    return d


# ------------------------------------------------------------------ subscriptions
def _audit(
    organization: Any, actor: Any, action: str, obj: Any, label: str, **changes: Any
) -> None:
    record(
        organization=organization,
        actor=actor,
        action=f"automation.{action}",
        entity_type=obj._meta.model_name,
        entity_id=obj.pk,
        entity_label=label,
        changes=changes,
    )


def _check_event_types(types: list[str]) -> list[str]:
    unknown = [t for t in types if t != "*" and t not in EVENT_TYPES]
    if unknown:
        raise ValidationFailed(field_errors={"event_types": [f"Unknown: {', '.join(unknown)}"]})
    if not types:
        raise ValidationFailed(field_errors={"event_types": ["Pick at least one event."]})
    return sorted(set(types))


def _check_url(url: str) -> None:
    if not url.startswith("https://") and not getattr(settings, "AUTOMATION_ALLOW_HTTP", False):
        raise ValidationFailed(field_errors={"target_url": ["Use an https:// URL."]})


@transaction.atomic
def save_subscription(
    *,
    organization: Organization,
    actor: User,
    data: dict[str, Any],
    subscription: WebhookSubscription | None = None,
) -> tuple[WebhookSubscription, str | None]:
    """Returns the subscription and, when it is new, its secret (shown once)."""
    sub = subscription or WebhookSubscription(organization=organization, created_by=actor)
    secret = None
    if sub._state.adding:
        secret = crypto.new_secret()
        sub.secret_encrypted = crypto.encrypt(secret)
    if "name" in data:
        sub.name = data["name"]
    if "target_url" in data:
        _check_url(data["target_url"])
        sub.target_url = data["target_url"]
    if "event_types" in data:
        sub.event_types = _check_event_types(list(data["event_types"]))
    if "is_active" in data:
        sub.is_active = data["is_active"]
        if sub.is_active:
            sub.disabled_reason = ""
    sub.save()
    _audit(
        organization,
        actor,
        "webhook_saved",
        sub,
        sub.name,
        url=sub.target_url,
        events=sub.event_types,
        active=sub.is_active,
    )
    return sub, secret


@transaction.atomic
def rotate_secret(
    *, organization: Organization, actor: User, subscription: WebhookSubscription
) -> str:
    secret = crypto.new_secret()
    sub = WebhookSubscription.objects.select_for_update().get(pk=subscription.pk)
    sub.previous_secret_encrypted = sub.secret_encrypted
    sub.secret_encrypted = crypto.encrypt(secret)
    sub.secret_rotated_at = timezone.now()
    sub.save()
    _audit(organization, actor, "webhook_secret_rotated", sub, sub.name)
    return secret


@transaction.atomic
def delete_subscription(
    *, organization: Organization, actor: User, subscription: WebhookSubscription
) -> None:
    _audit(organization, actor, "webhook_deleted", subscription, subscription.name)
    subscription.delete()


def send_test(
    *, organization: Organization, actor: User, subscription: WebhookSubscription
) -> WebhookDelivery:
    """Create an ``automation.test`` event for this subscription only and send it now."""
    with transaction.atomic():
        event = OutboxEvent.objects.create(
            organization=organization,
            event_type="automation.test",
            payload={"message": "Test event from SmartBiz", "requested_by": actor.email},
            status=OutboxStatus.DISPATCHED,
            dispatched_at=timezone.now(),
        )
        delivery = WebhookDelivery.objects.create(
            organization=organization,
            event=event,
            subscription=subscription,
            next_attempt_at=timezone.now(),
        )
        _audit(organization, actor, "webhook_tested", subscription, subscription.name)
    result = deliver(delivery.pk, force=True)
    return result or WebhookDelivery.objects.get(pk=delivery.pk)


# ------------------------------------------------------------------ API keys
KEY_PREFIX = "sbz_live_"


def hash_key(full_key: str) -> str:
    return hashlib.sha256(full_key.encode()).hexdigest()


@transaction.atomic
def create_api_key(
    *,
    organization: Organization,
    actor: User,
    granted: frozenset[str],
    name: str,
    permission_codes: list[str],
    expires_at: dt.datetime | None = None,
    allowed_ips: list[str] | None = None,
) -> tuple[ApiKey, str, str]:
    """Returns (key, full_key, signing_secret). The two secrets are shown once.
    A key can only carry permissions its creator holds (no escalation)."""
    from apps.organizations.permissions import all_codes

    codes = sorted(set(permission_codes))
    unknown = [c for c in codes if c not in all_codes()]
    if unknown:
        raise ValidationFailed(
            field_errors={"permission_codes": [f"Unknown: {', '.join(unknown)}"]}
        )
    missing = [c for c in codes if c not in granted]
    if missing:
        raise ValidationFailed(
            field_errors={"permission_codes": [f"You don't hold: {', '.join(missing)}"]}
        )
    if not codes:
        raise ValidationFailed(
            field_errors={"permission_codes": ["Grant at least one permission."]}
        )
    if expires_at and expires_at <= timezone.now():
        raise ValidationFailed(field_errors={"expires_at": ["Must be in the future."]})
    for _ in range(5):
        prefix = secrets.token_hex(4)
        if not ApiKey.objects.filter(prefix=prefix).exists():
            break
    full_key = f"{KEY_PREFIX}{prefix}_{secrets.token_urlsafe(32)}"
    signing_secret = crypto.new_secret("sbzsig_")
    try:
        key = ApiKey.objects.create(
            organization=organization,
            name=name,
            prefix=prefix,
            key_hash=hash_key(full_key),
            signing_secret_encrypted=crypto.encrypt(signing_secret),
            permission_codes=codes,
            allowed_ips=allowed_ips or [],
            expires_at=expires_at,
            created_by=actor,
        )
    except IntegrityError as exc:  # pragma: no cover - 4 billion prefixes
        raise BusinessRuleViolation("Try again.", code="key_collision") from exc
    _audit(organization, actor, "api_key_created", key, key.name, permissions=codes)
    return key, full_key, signing_secret


@transaction.atomic
def revoke_api_key(*, organization: Organization, actor: User, key: ApiKey) -> ApiKey:
    if key.revoked_at is None:
        key.revoked_at = timezone.now()
        key.save(update_fields=["revoked_at"])
        _audit(organization, actor, "api_key_revoked", key, key.name)
    return key


def parse_api_key(header: str) -> tuple[str, str] | None:
    """``Api-Key sbz_live_<prefix>_<secret>`` -> (prefix, full key)."""
    scheme, _, value = header.partition(" ")
    if scheme != "Api-Key" or not value.startswith(KEY_PREFIX):
        return None
    rest = value[len(KEY_PREFIX) :]
    prefix, sep, secret = rest.partition("_")
    if not sep or not prefix or not secret:
        return None
    return prefix, value
