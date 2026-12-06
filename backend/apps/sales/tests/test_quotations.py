"""Quotations (SAL-01): draft -> sent -> accepted (draft sales order) | rejected | expired."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest

from apps.audit.models import AuditLog
from apps.finance.models import JournalEntry
from apps.inventory.models import StockMovement
from apps.organizations.services import local_today
from apps.sales import services
from apps.sales.models import Quotation, SalesOrder
from tests.factories import OrganizationFactory
from tests.flows import tax_rate
from tests.isolation import make_product

D = Decimal
pytestmark = pytest.mark.django_db
BASE = "/api/v1/sales/quotations"


@pytest.fixture
def org():
    return OrganizationFactory()


@pytest.fixture
def client(org, make_member, auth_client):
    return auth_client(make_member(org, owner=True), org)


@pytest.fixture
def setup(org, client):
    customer = client.post("/api/v1/crm/customers/", {"name": "Karachi Mart"}, format="json").data
    tax = tax_rate(org, "10")
    chair = make_product(org, sku="CHAIR", name="Chair", sale_price=200, default_tax_rate=tax)
    return {"customer": customer, "chair": chair}


def _draft(client, setup, **extra):
    body = {
        "customer": setup["customer"]["id"],
        "lines": [
            {"product": str(setup["chair"].pk), "quantity": "3"},
            {"description": "Delivery charge", "quantity": "1", "unit_price": "150"},
        ],
        **extra,
    }
    r = client.post(f"{BASE}/", body, format="json")
    assert r.status_code == 201, r.data
    return r.data


def test_quote_totals_are_computed_server_side(client, setup):
    q = _draft(client, setup)
    assert q["status"] == "draft" and q["number"] == ""
    assert D(q["subtotal"]) == D("750.00")  # 3 x 200 + 150
    assert D(q["tax_total"]) == D("60.00")  # 10% on the chairs only
    assert D(q["grand_total"]) == D("810.00")
    assert [ln["line_no"] for ln in q["lines"]] == [1, 2]


def test_send_then_accept_creates_a_draft_order(org, client, setup):
    q = _draft(client, setup, customer_reference="RFQ-9")
    r = client.post(f"{BASE}/{q['id']}/send/")
    assert r.status_code == 200 and r.data["status"] == "sent"
    assert r.data["number"].startswith("QT-")
    r = client.post(f"{BASE}/{q['id']}/accept/")
    assert r.status_code == 200, r.data
    assert r.data["status"] == "accepted" and r.data["sales_order"]["status"] == "draft"
    so = SalesOrder.objects.get(pk=r.data["sales_order"]["id"])
    assert so.grand_total == D("810.00") and so.customer_reference == "RFQ-9"
    assert so.lines.count() == 2
    detail = client.get(f"/api/v1/sales/orders/{so.pk}/").data
    assert detail["source_quotation"]["number"] == r.data["number"]
    # A quotation never touches stock or the ledger.
    assert not StockMovement.objects.filter(organization=org, quantity__lt=0).exists()
    assert not JournalEntry.objects.filter(organization=org, source_type__icontains="quot").exists()
    actions = set(AuditLog.objects.filter(organization=org).values_list("action", flat=True))
    assert {"sales.quotation_saved", "sales.quotation_sent", "sales.quotation_accepted"} <= actions


def test_state_rules(client, setup):
    q = _draft(client, setup)
    assert client.post(f"{BASE}/{q['id']}/accept/").status_code == 409  # not sent yet
    assert client.post(f"{BASE}/{q['id']}/reject/").status_code == 409
    client.post(f"{BASE}/{q['id']}/send/")
    assert client.post(f"{BASE}/{q['id']}/send/").status_code == 409
    edit = {"customer": setup["customer"]["id"], "lines": [{"description": "x", "quantity": "1"}]}
    assert client.put(f"{BASE}/{q['id']}/", edit, format="json").status_code == 409
    assert client.delete(f"{BASE}/{q['id']}/").status_code == 409
    r = client.post(f"{BASE}/{q['id']}/reject/")
    assert r.status_code == 200 and r.data["status"] == "rejected"
    assert client.post(f"{BASE}/{q['id']}/accept/").status_code == 409


def test_accept_is_idempotent_and_only_creates_one_order(org, client, setup):
    q = _draft(client, setup)
    client.post(f"{BASE}/{q['id']}/send/")
    h = {"HTTP_IDEMPOTENCY_KEY": "accept-once"}
    a = client.post(f"{BASE}/{q['id']}/accept/", **h)
    b = client.post(f"{BASE}/{q['id']}/accept/", **h)
    assert a.status_code == b.status_code == 200 and a.data == b.data
    assert client.post(f"{BASE}/{q['id']}/accept/").status_code == 409  # without the key
    assert SalesOrder.objects.filter(organization=org).count() == 1


def test_expired_quotation_cannot_be_accepted(org, client, setup):
    today = local_today(org)
    q = _draft(client, setup, quote_date=str(today - dt.timedelta(days=10)), valid_until=str(today))
    client.post(f"{BASE}/{q['id']}/send/")
    Quotation.objects.filter(pk=q["id"]).update(valid_until=today - dt.timedelta(days=1))
    r = client.post(f"{BASE}/{q['id']}/accept/")
    assert r.status_code == 409 and r.data["error"]["code"] == "quotation_expired"
    assert not SalesOrder.objects.filter(organization=org).exists()


def test_daily_expiry_job(org, client, setup):
    today = local_today(org)
    q = _draft(client, setup, valid_until=str(today))
    client.post(f"{BASE}/{q['id']}/send/")
    assert services.expire_quotations(organization=org, today=today) == 0
    assert services.expire_quotations(organization=org, today=today + dt.timedelta(days=1)) == 1
    assert client.get(f"{BASE}/{q['id']}/").data["status"] == "expired"


def test_validation(client, setup):
    r = client.post(f"{BASE}/", {"customer": setup["customer"]["id"], "lines": []}, format="json")
    assert r.status_code == 400
    q = {
        "customer": setup["customer"]["id"],
        "quote_date": "2026-05-10",
        "valid_until": "2026-05-01",
        "lines": [{"description": "x", "quantity": "1"}],
    }
    r = client.post(f"{BASE}/", q, format="json")
    assert r.status_code == 400 and "valid_until" in r.data["error"]["field_errors"]


def test_draft_edit_and_delete(client, setup):
    q = _draft(client, setup)
    edit = {
        "customer": setup["customer"]["id"],
        "lines": [{"description": "Consulting", "quantity": "2", "unit_price": "500"}],
    }
    r = client.put(f"{BASE}/{q['id']}/", edit, format="json")
    assert r.status_code == 200 and D(r.data["grand_total"]) == D("1000.00")
    assert client.delete(f"{BASE}/{q['id']}/").status_code == 204
    assert client.get(f"{BASE}/").data["count"] == 0


def test_list_filters(client, setup):
    a = _draft(client, setup)
    _draft(client, setup)
    client.post(f"{BASE}/{a['id']}/send/")
    assert client.get(f"{BASE}/", {"status": "sent"}).data["count"] == 1
    assert client.get(f"{BASE}/", {"search": "karachi"}).data["count"] == 2


def test_permissions(org, make_member, auth_client, client, setup):
    q = _draft(client, setup)
    viewer = auth_client(make_member(org, roles=["Viewer"]), org)
    assert viewer.get(f"{BASE}/").status_code in (200, 403)
    assert viewer.post(f"{BASE}/{q['id']}/send/").status_code == 403
    other_org = OrganizationFactory()
    other = auth_client(make_member(other_org, owner=True), other_org)
    assert other.get(f"{BASE}/{q['id']}/").status_code == 404
