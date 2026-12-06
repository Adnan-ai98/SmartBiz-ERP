from __future__ import annotations

from decimal import Decimal

import pytest

from apps.inventory.models import UnitOfMeasure, Warehouse
from tests.factories import OrganizationFactory

pytestmark = pytest.mark.django_db


@pytest.fixture
def org():
    return OrganizationFactory()


@pytest.fixture
def client(org, make_member, auth_client):
    return auth_client(make_member(org, roles=["Inventory Manager"]), org)


def test_product_stock_flow_through_api(org, client):
    pcs = UnitOfMeasure.objects.get(organization=org, code="pcs")
    wh = Warehouse.objects.get(organization=org, is_default=True)
    r = client.post(
        "/api/v1/inventory/products/",
        {
            "sku": "CH-01",
            "name": "Office chair",
            "uom": str(pcs.pk),
            "sale_price": "15000",
            "reorder_level": "3",
        },
        format="json",
    )
    assert r.status_code == 201, r.data
    pid = r.data["id"]
    dup = client.post(
        "/api/v1/inventory/products/",
        {"sku": "CH-01", "name": "x", "uom": str(pcs.pk)},
        format="json",
    )
    assert dup.status_code == 400 and "sku" in dup.data["error"]["field_errors"]

    r = client.post(
        "/api/v1/inventory/opening-stock/",
        {"product": pid, "warehouse": str(wh.pk), "quantity": "10", "unit_cost": "9000"},
        format="json",
    )
    assert r.status_code == 201, r.data
    assert r.data["movements"][0]["journal_entry"]["number"].startswith("STK-")

    r = client.post(
        "/api/v1/inventory/adjustments/",
        {"product": pid, "warehouse": str(wh.pk), "quantity_change": "-20", "reason": "count"},
        format="json",
    )
    assert r.status_code == 409 and r.data["error"]["code"] == "insufficient_stock"

    r = client.post(
        "/api/v1/inventory/adjustments/",
        {"product": pid, "warehouse": str(wh.pk), "quantity_change": "-8", "reason": "count"},
        format="json",
    )
    assert r.status_code == 201

    p = client.get(f"/api/v1/inventory/products/{pid}/").data
    assert Decimal(p["on_hand"]) == 2 and Decimal(p["value"]) == Decimal("18000.00")
    low = client.get("/api/v1/inventory/stock-levels/?below_reorder=true").data["results"]
    assert [x["product"]["sku"] for x in low] == ["CH-01"]
    assert client.get(f"/api/v1/inventory/products/{pid}/movements/").data["count"] == 2
    val = client.get("/api/v1/inventory/reports/valuation/").data
    assert val["total_value"] == Decimal("18000.00")


def test_reconciliation_report_needs_finance_permission(org, make_member, auth_client, client):
    assert client.get("/api/v1/finance/reports/inventory-reconciliation/").status_code == 403
    acct = auth_client(make_member(org, roles=["Accountant"]), org)
    r = acct.get("/api/v1/finance/reports/inventory-reconciliation/")
    assert r.status_code == 200 and r.data["reconciled"] is True


def test_viewer_cannot_adjust(org, make_member, auth_client):
    c = auth_client(make_member(org, roles=["Viewer"]), org)
    assert c.get("/api/v1/inventory/products/").status_code == 200
    assert c.post("/api/v1/inventory/adjustments/", {}, format="json").status_code == 403


def test_cannot_reference_another_orgs_unit(org, client):
    foreign = UnitOfMeasure.objects.filter(organization=OrganizationFactory()).first()
    r = client.post(
        "/api/v1/inventory/products/",
        {"sku": "X", "name": "X", "uom": str(foreign.pk)},
        format="json",
    )
    assert r.status_code == 400 and "uom" in r.data["error"]["field_errors"]
