"""Purchase requests: draft -> submit (event with approvers) -> approve/reject -> PO."""

from __future__ import annotations

from decimal import Decimal

import pytest

from apps.automation.models import OutboxEvent
from apps.procurement.models import PurchaseRequest
from tests.factories import OrganizationFactory
from tests.isolation import make_product

D = Decimal
pytestmark = pytest.mark.django_db
PR = "/api/v1/procurement/purchase-requests"


@pytest.fixture
def org():
    return OrganizationFactory()


@pytest.fixture
def owner(org, make_member):
    return make_member(org, owner=True)


@pytest.fixture
def boss(org, owner, auth_client):
    return auth_client(owner, org)


@pytest.fixture
def staff(org, make_member, auth_client):
    return auth_client(make_member(org, roles=["Employee"]), org)


@pytest.fixture
def product(org):
    return make_product(org, sku="A4", name="A4 paper", standard_cost=D("950"))


def _create(client, product, qty="10"):
    r = client.post(
        PR + "/",
        {"justification": "Running low", "lines": [{"product": str(product.pk), "quantity": qty}]},
        format="json",
    )
    assert r.status_code == 201, r.data
    return r.data


def test_request_submit_approve_and_order(org, boss, staff, product):
    pr = _create(staff, product)
    assert pr["number"].startswith("PR-") and pr["status"] == "draft"
    assert pr["estimated_total"] == "9500.00"  # standard cost used as the estimate
    r = staff.post(f"{PR}/{pr['id']}/submit/")
    assert r.status_code == 200 and r.data["status"] == "submitted"
    ev = OutboxEvent.objects.get(
        organization=org, event_type="procurement.purchase_request_submitted"
    )
    assert ev.payload["number"] == pr["number"] and ev.payload["approvers"]
    # the requester can't approve
    assert staff.post(f"{PR}/{pr['id']}/approve/").status_code == 403
    # reject needs a reason
    assert boss.post(f"{PR}/{pr['id']}/reject/", {}, format="json").status_code == 400
    r = boss.post(f"{PR}/{pr['id']}/approve/", {"comment": "OK"}, format="json")
    assert r.status_code == 200 and r.data["status"] == "approved"
    assert OutboxEvent.objects.filter(event_type="procurement.purchase_request_decided").exists()
    sup = boss.post("/api/v1/procurement/suppliers/", {"name": "Paper Mills"}, format="json").data
    r = boss.post(
        f"{PR}/create-order/", {"request_ids": [pr["id"]], "supplier": sup["id"]}, format="json"
    )
    assert r.status_code == 201, r.data
    assert r.data["status"] == "draft" and r.data["lines"][0]["quantity"] == "10.0000"
    assert PurchaseRequest.objects.get(pk=pr["id"]).status == "ordered"
    # can't order the same request twice
    r = boss.post(
        f"{PR}/create-order/", {"request_ids": [pr["id"]], "supplier": sup["id"]}, format="json"
    )
    assert r.status_code == 409


def test_requesters_see_only_their_own(org, boss, staff, product, make_member, auth_client):
    mine = _create(staff, product)
    other = auth_client(make_member(org, roles=["Employee"]), org)
    _create(other, product)
    assert staff.get(PR + "/").data["count"] == 1
    assert other.get(f"{PR}/{mine['id']}/").status_code == 404
    assert boss.get(PR + "/").data["count"] == 2
    viewer = auth_client(make_member(org, roles=["Sales Rep"]), org)
    assert viewer.get(PR + "/").status_code == 403


def test_only_drafts_are_editable(boss, product):
    pr = _create(boss, product)
    r = boss.put(
        f"{PR}/{pr['id']}/",
        {"lines": [{"product": str(product.pk), "quantity": "3"}]},
        format="json",
    )
    assert r.status_code == 200 and r.data["lines"][0]["quantity"] == "3.0000"
    boss.post(f"{PR}/{pr['id']}/submit/")
    r = boss.put(
        f"{PR}/{pr['id']}/",
        {"lines": [{"product": str(product.pk), "quantity": "4"}]},
        format="json",
    )
    assert r.status_code == 409
    assert boss.delete(f"{PR}/{pr['id']}/").status_code == 409


def test_line_validation(boss):
    r = boss.post(PR + "/", {"lines": [{"quantity": "1"}]}, format="json")
    assert r.status_code == 400 and "lines[0].description" in r.data["error"]["field_errors"]
    r = boss.post(PR + "/", {"lines": []}, format="json")
    assert r.status_code == 400
