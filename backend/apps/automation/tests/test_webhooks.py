"""Outbound automation (AI_AND_N8N_INTEGRATION §B9): outbox atomicity, dispatcher,
signing, retries with backoff, dead letter, 410/400 handling, admin API."""

from __future__ import annotations

import datetime as dt
import json

import httpx
import pytest
import respx
from django.db import transaction
from django.utils import timezone

from apps.automation import crypto, services, signing
from apps.automation.models import DeliveryStatus, OutboxEvent, WebhookDelivery
from apps.automation.services import BACKOFF_SECONDS, MAX_ATTEMPTS, emit_event
from tests.factories import OrganizationFactory

pytestmark = pytest.mark.django_db
URL = "https://n8n.example.test/webhook/smartbiz"
AUTO = "/api/v1/automation"


@pytest.fixture
def org():
    return OrganizationFactory(base_currency="PKR", locale="en-PK")


@pytest.fixture
def owner(org, make_member):
    return make_member(org, owner=True)


@pytest.fixture
def client(org, owner, auth_client):
    return auth_client(owner, org)


@pytest.fixture
def sub(org, owner):
    s, secret = services.save_subscription(
        organization=org,
        actor=owner,
        data={"name": "n8n", "target_url": URL, "event_types": ["sales.order_confirmed"]},
    )
    s.plain_secret = secret
    return s


def _emit(org, event_type="sales.order_confirmed", **payload):
    with transaction.atomic():
        return emit_event(organization=org, event_type=event_type, payload=payload or {"n": 1})


def _due_now():
    WebhookDelivery.objects.update(next_attempt_at=timezone.now())


# ------------------------------------------------------------------ outbox
def test_outbox_row_rolls_back_with_the_business_change(org):
    with pytest.raises(RuntimeError), transaction.atomic():
        emit_event(organization=org, event_type="sales.order_confirmed", payload={})
        raise RuntimeError("service failed after emitting")
    assert not OutboxEvent.objects.exists()


def test_dispatcher_creates_one_delivery_per_matching_subscription(org, owner, sub):
    services.save_subscription(
        organization=org,
        actor=owner,
        data={"name": "all", "target_url": URL + "/all", "event_types": ["*"]},
    )
    services.save_subscription(
        organization=org,
        actor=owner,
        data={
            "name": "hr only",
            "target_url": URL + "/hr",
            "event_types": ["hr.employee_onboarded"],
        },
    )
    other = OrganizationFactory()
    _emit(org)
    _emit(other)
    ids = services.dispatch_outbox()
    assert len(ids) == 2  # 'n8n' and 'all', not 'hr only', nothing for the other org
    assert services.dispatch_outbox() == []  # re-running creates nothing
    assert OutboxEvent.objects.filter(status="dispatched").count() == 2
    assert WebhookDelivery.objects.count() == 2


# ------------------------------------------------------------------ signing
def test_signature_known_vector_and_verification():
    body = b'{"a":1}'
    assert signing.sign("secret", 1700000000, body) == (
        "v1=" + __import__("hmac").new(b"secret", b"1700000000." + body, "sha256").hexdigest()
    )
    header = signing.sign("secret", 1700000000, body)
    assert signing.verify("secret", "1700000000", body, header, now=1700000100)
    assert not signing.verify("secret", "1700000000", b'{"a":2}', header, now=1700000100)
    assert not signing.verify("secret", "1700000000", body, header, now=1700000000 + 301)
    assert not signing.verify("other", "1700000000", body, header, now=1700000100)
    assert not signing.verify("secret", None, body, header)


@respx.mock
def test_delivery_is_signed_and_carries_the_envelope(org, sub):
    route = respx.post(URL).mock(return_value=httpx.Response(200))
    ev = _emit(org, number="SO-1", grand_total="100.00")
    [d_id] = services.dispatch_outbox()
    d = services.deliver(d_id)
    assert d.status == DeliveryStatus.SUCCEEDED and d.attempt_count == 1
    req = route.calls.last.request
    body = req.content
    assert req.headers["X-SmartBiz-Event"] == "sales.order_confirmed"
    assert req.headers["X-SmartBiz-Event-Id"] == str(ev.pk)
    assert signing.verify(
        sub.plain_secret,
        req.headers["X-SmartBiz-Timestamp"],
        body,
        req.headers["X-SmartBiz-Signature"],
    )
    env = json.loads(body)
    assert env["event_id"] == str(ev.pk) and env["organization"]["name"] == org.name
    assert env["data"]["currency"] == "PKR" and env["data"]["locale"] == "en-PK"
    assert env["data"]["number"] == "SO-1"
    # a succeeded delivery is never sent again
    assert services.deliver(d_id) is None
    assert route.call_count == 1


# ------------------------------------------------------------------ retries
@respx.mock
def test_retry_with_backoff_then_success(org, sub):
    route = respx.post(URL).mock(
        side_effect=[
            httpx.Response(500, text="boom"),
            httpx.ConnectError("down"),
            httpx.Response(204),
        ]
    )
    _emit(org)
    [d_id] = services.dispatch_outbox()
    before = timezone.now()
    d = services.deliver(d_id)
    assert d.status == DeliveryStatus.RETRYING and d.last_status_code == 500
    wait = (d.next_attempt_at - before).total_seconds()
    assert BACKOFF_SECONDS[0] <= wait <= BACKOFF_SECONDS[0] * 1.1 + 2
    assert services.deliver(d_id) is None  # not due yet
    _due_now()
    d = services.deliver(d_id)
    assert d.status == DeliveryStatus.RETRYING and "ConnectError" in d.last_error
    assert BACKOFF_SECONDS[1] <= (d.next_attempt_at - timezone.now()).total_seconds() + 2
    _due_now()
    assert services.due_deliveries() == [d_id]
    d = services.deliver(d_id)
    assert d.status == DeliveryStatus.SUCCEEDED and d.attempt_count == 3
    assert route.call_count == 3


@respx.mock
def test_dead_letter_after_max_attempts_and_manual_retry(org, owner, sub, client):
    respx.post(URL).mock(return_value=httpx.Response(503))
    _emit(org)
    [d_id] = services.dispatch_outbox()
    for _ in range(MAX_ATTEMPTS):
        _due_now()
        d = services.deliver(d_id)
    assert d.status == DeliveryStatus.DEAD and d.attempt_count == MAX_ATTEMPTS
    assert d.next_attempt_at is None
    # manual retry from the admin API starts over and sends now
    respx.post(URL).mock(return_value=httpx.Response(200))
    r = client.post(f"{AUTO}/deliveries/{d_id}/retry/")
    assert r.status_code == 200 and r.data["status"] == "succeeded" and r.data["attempt_count"] == 1
    assert client.post(f"{AUTO}/deliveries/{d_id}/retry/").status_code == 409


@respx.mock
def test_400_is_dead_and_410_disables_the_subscription(org, owner, sub):
    respx.post(URL).mock(return_value=httpx.Response(400, text="bad payload"))
    _emit(org)
    [d1] = services.dispatch_outbox()
    assert services.deliver(d1).status == DeliveryStatus.DEAD
    respx.post(URL).mock(return_value=httpx.Response(410))
    _emit(org)
    [d2] = services.dispatch_outbox()
    assert services.deliver(d2).status == DeliveryStatus.DEAD
    sub.refresh_from_db()
    assert not sub.is_active and "410" in sub.disabled_reason
    _emit(org)
    assert services.dispatch_outbox() == []  # disabled: no new deliveries


@respx.mock
def test_celery_tasks_dispatch_and_deliver(org, sub):
    from apps.automation.tasks import dispatch_outbox, retry_due_deliveries

    route = respx.post(URL).mock(return_value=httpx.Response(200))
    _emit(org)
    assert dispatch_outbox.delay().get() == 1  # eager: deliveries are sent right away
    assert route.call_count == 1
    assert retry_due_deliveries.delay().get() == 0


@respx.mock
def test_secret_rotation_sends_both_signatures_for_24h(org, owner, sub):
    route = respx.post(URL).mock(return_value=httpx.Response(200))
    old = sub.plain_secret
    new = services.rotate_secret(organization=org, actor=owner, subscription=sub)
    _emit(org)
    [d] = services.dispatch_outbox()
    services.deliver(d)
    req = route.calls.last.request
    ts, sig = req.headers["X-SmartBiz-Timestamp"], req.headers["X-SmartBiz-Signature"]
    assert signing.verify(new, ts, req.content, sig) and signing.verify(old, ts, req.content, sig)
    sub.refresh_from_db()
    sub.secret_rotated_at = timezone.now() - dt.timedelta(hours=25)
    sub.save()
    _emit(org)
    [d] = services.dispatch_outbox()
    services.deliver(d)
    req = route.calls.last.request
    sig = req.headers["X-SmartBiz-Signature"]
    assert not signing.verify(old, req.headers["X-SmartBiz-Timestamp"], req.content, sig)


def test_secrets_are_encrypted_at_rest(sub):
    assert sub.plain_secret not in sub.secret_encrypted
    assert crypto.decrypt(sub.secret_encrypted) == sub.plain_secret


# ------------------------------------------------------------------ admin API
@respx.mock
def test_webhook_admin_api(client, org):
    respx.post(URL).mock(return_value=httpx.Response(200))
    r = client.post(
        f"{AUTO}/webhooks/",
        {"name": "n8n", "target_url": URL, "event_types": ["sales.invoice_posted"]},
        format="json",
    )
    assert r.status_code == 201 and r.data["secret"].startswith("whsec_")
    hook = r.data
    assert "secret" not in client.get(f"{AUTO}/webhooks/{hook['id']}/").data
    r = client.post(
        f"{AUTO}/webhooks/",
        {"name": "x", "target_url": URL, "event_types": ["nope.event"]},
        format="json",
    )
    assert r.status_code == 400
    r = client.post(f"{AUTO}/webhooks/{hook['id']}/test/")
    assert r.status_code == 200 and r.data["status"] == "succeeded"
    assert r.data["event"]["event_type"] == "automation.test"
    r = client.post(f"{AUTO}/webhooks/{hook['id']}/rotate-secret/")
    assert r.status_code == 200 and r.data["secret"] != hook["secret"]
    assert len(client.get(f"{AUTO}/event-types/").data) >= 10
    assert client.get(f"{AUTO}/deliveries/").data["count"] == 1
    assert client.get(f"{AUTO}/events/?event_type=automation.test").data["count"] == 1
    r = client.patch(f"{AUTO}/webhooks/{hook['id']}/", {"is_active": False}, format="json")
    assert r.status_code == 200 and r.data["is_active"] is False
    assert client.delete(f"{AUTO}/webhooks/{hook['id']}/").status_code == 204


def test_http_targets_rejected_unless_allowed(client, settings):
    settings.AUTOMATION_ALLOW_HTTP = False
    r = client.post(
        f"{AUTO}/webhooks/",
        {"name": "n8n", "target_url": "http://n8n.local/x", "event_types": ["*"]},
        format="json",
    )
    assert r.status_code == 400 and "target_url" in r.data["error"]["field_errors"]


def test_admin_api_needs_permissions(org, make_member, auth_client):
    rep = auth_client(make_member(org, roles=["Sales Rep"]), org)
    for url in (
        "webhooks/",
        "events/",
        "deliveries/",
        "api-keys/",
        "inbound-events/",
        "event-types/",
    ):
        assert rep.get(f"{AUTO}/{url}").status_code == 403, url
    viewer = auth_client(make_member(org, roles=["Viewer"]), org)
    assert viewer.get(f"{AUTO}/events/").status_code == 403  # payloads can hold personal data
    admin = auth_client(make_member(org, roles=["Admin"]), org)
    assert admin.get(f"{AUTO}/events/").status_code == 200


def test_emit_kicks_dispatch_after_commit(org, settings, django_capture_on_commit_callbacks):
    settings.AUTOMATION_DISPATCH_ON_COMMIT = True
    with django_capture_on_commit_callbacks(execute=True) as callbacks:
        _emit(org)
    assert len(callbacks) == 1
    assert OutboxEvent.objects.get().status == "dispatched"  # eager task ran
