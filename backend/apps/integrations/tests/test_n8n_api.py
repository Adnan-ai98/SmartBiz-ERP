"""Inbound n8n API (§B6/§B9): API keys, HMAC, idempotency, rate limit, endpoints."""

from __future__ import annotations

import datetime as dt
import json
import time

import pytest
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.automation import services, signing
from apps.automation.models import ApiKey, InboundEvent, OutboxEvent
from apps.crm.models import Customer
from apps.hr.models import Employee
from apps.integrations.tasks import emit_daily_summary_if_due
from apps.procurement.models import PurchaseRequest
from tests.factories import OrganizationFactory
from tests.flows import opening_stock, service_invoice
from tests.isolation import make_product

pytestmark = pytest.mark.django_db
N8N = "/api/v1/integrations/n8n"
TODAY = dt.date.today()
ALL = [
    "reports.view_daily_summary",
    "sales.view_invoice",
    "inventory.view_stock",
    "hr.view_employee",
    "automation.write_callbacks",
    "procurement.create_purchase_request",
]


@pytest.fixture
def org():
    return OrganizationFactory()


@pytest.fixture
def owner(org, make_member):
    return make_member(org, owner=True)


@pytest.fixture
def key(org, owner):
    from apps.organizations.models import Membership
    from apps.organizations.rbac import effective_permissions

    perms = effective_permissions(Membership.objects.get(organization=org, user=owner))
    k, full, secret = services.create_api_key(
        organization=org, actor=owner, granted=perms, name="n8n", permission_codes=ALL
    )
    return {"obj": k, "full": full, "secret": secret}


def _client(api_client, key):
    api_client.credentials(HTTP_AUTHORIZATION=f"Api-Key {key['full']}")
    return api_client


def _signed_post(client, url, body, secret, idem="k1", ts=None):
    raw = json.dumps(body).encode()
    ts = ts or int(time.time())
    headers = {
        "HTTP_X_SMARTBIZ_TIMESTAMP": str(ts),
        "HTTP_X_SMARTBIZ_SIGNATURE": signing.sign(secret, ts, raw),
    }
    if idem:
        headers["HTTP_IDEMPOTENCY_KEY"] = idem
    return client.generic("POST", url, raw, content_type="application/json", **headers)


# ------------------------------------------------------------------ authentication
def test_key_is_hashed_and_shown_once(key, org, owner, auth_client):
    k = key["obj"]
    assert key["full"].startswith(f"sbz_live_{k.prefix}_")
    assert key["full"] not in k.key_hash and len(k.key_hash) == 64
    r = auth_client(owner, org).get("/api/v1/automation/api-keys/")
    assert r.status_code == 200 and "key" not in r.data[0] and r.data[0]["status"] == "active"


def test_inbound_rejections(api_client, key, org):
    url = f"{N8N}/stock/low/"
    assert api_client.get(url).status_code == 401  # no key
    api_client.credentials(HTTP_AUTHORIZATION="Api-Key sbz_live_nope_wrong")
    assert api_client.get(url).status_code == 401
    api_client.credentials(HTTP_AUTHORIZATION=key["full"])  # missing scheme
    assert api_client.get(url).status_code == 401
    api_client.credentials(HTTP_AUTHORIZATION=f"Api-Key {key['full']}x")  # tampered
    assert api_client.get(url).status_code == 401
    c = _client(api_client, key)
    assert c.get(url).status_code == 200
    # JWT org header is irrelevant: the key decides the tenant
    # revoked and expired keys
    ApiKey.objects.filter(pk=key["obj"].pk).update(expires_at=timezone.now() - dt.timedelta(1))
    assert c.get(url).status_code == 401
    ApiKey.objects.filter(pk=key["obj"].pk).update(expires_at=None, revoked_at=timezone.now())
    assert c.get(url).status_code == 401


def test_key_permissions_and_ip_allowlist(api_client, org, owner):
    from apps.organizations.models import Membership
    from apps.organizations.rbac import effective_permissions

    perms = effective_permissions(Membership.objects.get(organization=org, user=owner))
    _, full, _ = services.create_api_key(
        organization=org,
        actor=owner,
        granted=perms,
        name="stock only",
        permission_codes=["inventory.view_stock"],
        allowed_ips=["10.1.2.3"],
    )
    api_client.credentials(HTTP_AUTHORIZATION=f"Api-Key {full}")
    assert api_client.get(f"{N8N}/stock/low/", REMOTE_ADDR="10.1.2.3").status_code == 200
    assert api_client.get(f"{N8N}/stock/low/", REMOTE_ADDR="10.9.9.9").status_code == 401
    r = api_client.get(f"{N8N}/invoices/overdue/", REMOTE_ADDR="10.1.2.3")
    assert r.status_code == 403  # key lacks sales.view_invoice


def test_keys_cannot_exceed_their_creators_permissions(org, make_member, auth_client):
    admin = auth_client(make_member(org, roles=["Admin"]), org)
    r = admin.post(
        "/api/v1/automation/api-keys/",
        {"name": "x", "permission_codes": ["hr.view_salary"]},
        format="json",
    )
    assert r.status_code == 400  # admins don't hold salary permissions
    r = admin.post(
        "/api/v1/automation/api-keys/",
        {"name": "x", "permission_codes": ["inventory.view_stock"]},
        format="json",
    )
    assert r.status_code == 201 and r.data["key"].startswith("sbz_live_")
    assert r.data["signing_secret"].startswith("sbzsig_")
    r = admin.post(f"/api/v1/automation/api-keys/{r.data['id']}/revoke/")
    assert r.status_code == 200 and r.data["status"] == "revoked"


def test_rate_limit_per_key(api_client, key, settings):
    from apps.automation.inbound import ApiKeyRateThrottle

    ApiKeyRateThrottle.rate = "3/min"
    try:
        c = _client(api_client, key)
        codes = [c.get(f"{N8N}/stock/low/").status_code for _ in range(4)]
        assert codes == [200, 200, 200, 429]
    finally:
        ApiKeyRateThrottle.rate = "300/min"


# ------------------------------------------------------------------ POST: HMAC + idempotency
def test_create_purchase_request_action(api_client, key, org):
    make_product(org, sku="A4", name="A4 paper", standard_cost=100)
    c = _client(api_client, key)
    body = {"justification": "Auto-reorder", "lines": [{"sku": "A4", "quantity": "50"}]}
    r = _signed_post(c, f"{N8N}/actions/create-purchase-request/", body, key["secret"], "evt-1")
    assert r.status_code == 201, r.data
    assert r.data["status"] == "submitted" and r.data["estimated_total"] == "5000.00"
    pr = PurchaseRequest.objects.get(organization=org)
    assert pr.source == "automation" and pr.requested_by is None
    assert AuditLog.objects.filter(
        organization=org, action="procurement.request_saved", actor_type="api_key"
    ).exists()
    assert OutboxEvent.objects.filter(event_type="procurement.purchase_request_submitted").exists()
    # same Idempotency-Key -> original answer, no second request
    r2 = _signed_post(c, f"{N8N}/actions/create-purchase-request/", body, key["secret"], "evt-1")
    assert r2.status_code == 201 and r2.data == r.data and r2["Idempotent-Replayed"] == "true"
    assert PurchaseRequest.objects.count() == 1
    assert InboundEvent.objects.get().status == "processed"
    # same key with a different body is refused, not answered with the old result
    other = {**body, "justification": "Something else"}
    r3 = _signed_post(c, f"{N8N}/actions/create-purchase-request/", other, key["secret"], "evt-1")
    assert r3.status_code == 422 and r3.data["error"]["code"] == "idempotency_key_reused"
    assert PurchaseRequest.objects.count() == 1


def test_post_rejections(api_client, key, org):
    c = _client(api_client, key)
    url = f"{N8N}/callbacks/"
    body = {"workflow": "payment-reminder", "status": "success"}
    raw = json.dumps(body).encode()
    r = c.generic("POST", url, raw, content_type="application/json", HTTP_IDEMPOTENCY_KEY="a")
    assert r.status_code == 401 and r.data["error"]["code"] == "bad_signature"
    old = int(time.time()) - 600
    r = _signed_post(c, url, body, key["secret"], "b", ts=old)  # replayed/old timestamp
    assert r.status_code == 401
    ts = int(time.time())
    r = c.generic(
        "POST",
        url,
        json.dumps({**body, "status": "failed"}).encode(),
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY="c",
        HTTP_X_SMARTBIZ_TIMESTAMP=str(ts),
        HTTP_X_SMARTBIZ_SIGNATURE=signing.sign(key["secret"], ts, raw),
    )  # tampered body
    assert r.status_code == 401
    r = _signed_post(c, url, body, key["secret"], idem=None)
    assert r.status_code == 400 and r.data["error"]["code"] == "idempotency_key_required"
    r = _signed_post(c, url, body, key["secret"], "d")
    assert r.status_code == 200 and r.data == {"received": True}
    assert AuditLog.objects.filter(action="automation.workflow_callback").exists()
    r = _signed_post(
        c, url, {**body, "event_id": "00000000-0000-0000-0000-000000000000"}, key["secret"], "e"
    )
    assert r.status_code == 400
    assert InboundEvent.objects.get(idempotency_key="e").status == "rejected"
    # the same key reused for another action is refused
    r = _signed_post(
        c,
        f"{N8N}/actions/create-purchase-request/",
        {"lines": [{"description": "x", "quantity": "1"}]},
        key["secret"],
        "d",
    )
    assert r.status_code == 400 and r.data["error"]["code"] == "idempotency_key_reused"


# ------------------------------------------------------------------ GET endpoints
def test_read_endpoints(api_client, key, org, owner):
    c = _client(api_client, key)
    cust = Customer.objects.create(
        organization=org, code="C1", name="Crescent", email="ar@crescent.example"
    )
    service_invoice(
        org,
        owner,
        cust,
        "700",
        invoice_date=TODAY - dt.timedelta(days=20),
        due_date=TODAY - dt.timedelta(days=5),
    )
    paper = make_product(org, sku="A4", name="A4", reorder_level=10, reorder_quantity=50)
    opening_stock(org, paper, "4", "10")
    emp = Employee.objects.create(
        organization=org,
        employee_code="E1",
        first_name="Sara",
        work_email="sara@example.test",
        date_of_joining=TODAY,
    )

    r = c.get(f"{N8N}/invoices/overdue/")
    assert r.status_code == 200
    inv = r.data["invoices"][0]
    assert inv["customer"]["email"] == "ar@crescent.example" and inv["days_overdue"] == 5
    assert r.data["currency"] == org.base_currency

    r = c.get(f"{N8N}/stock/low/")
    assert [i["sku"] for i in r.data["items"]] == ["A4"]

    r = c.get(f"{N8N}/employees/{emp.pk}/onboarding/")
    assert r.status_code == 200 and r.data["work_email"] == "sara@example.test"
    other = OrganizationFactory()
    foreign = Employee.objects.create(
        organization=other, employee_code="E1", first_name="X", date_of_joining=TODAY
    )
    assert c.get(f"{N8N}/employees/{foreign.pk}/onboarding/").status_code == 404

    r = c.get(f"{N8N}/reports/daily-summary/?date={TODAY - dt.timedelta(days=20)}")
    assert r.status_code == 200
    assert r.data["sales"]["revenue"] == "700.00" and r.data["low_stock_count"] == 1
    assert r.data["currency"] == org.base_currency


def test_daily_summary_event_at_8am_local_once_per_day(org):
    from zoneinfo import ZoneInfo

    tz = ZoneInfo(org.timezone)
    eight = dt.datetime.combine(TODAY, dt.time(8, 15), tzinfo=tz)
    assert emit_daily_summary_if_due(org, eight.replace(hour=7)) is False
    assert emit_daily_summary_if_due(org, eight) is True
    assert emit_daily_summary_if_due(org, eight) is False
    ev = OutboxEvent.objects.get(event_type="reports.daily_summary_ready")
    assert ev.payload["date"] == str(TODAY - dt.timedelta(days=1))


def test_daily_summary_task(org):
    from apps.integrations.tasks import emit_daily_summaries

    assert emit_daily_summaries.delay().get() in (0, 1)
