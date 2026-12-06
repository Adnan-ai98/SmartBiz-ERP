"""Decision D12 (approved 2026-12-04): stock lines are invoiceable only up to
delivered minus previously invoiced. Services keep their existing rule."""

from __future__ import annotations

from decimal import Decimal

import pytest

from apps.inventory.models import StockMovement
from apps.sales import services
from apps.sales.models import CustomerInvoice, SalesOrderLine
from tests.factories import OrganizationFactory
from tests.flows import balance, ledger_lines, opening_stock, race, tax_rate, trial_balance_ok
from tests.isolation import make_product

D = Decimal
pytestmark = pytest.mark.django_db
BASE = "/api/v1/sales"


@pytest.fixture
def org():
    return OrganizationFactory()


@pytest.fixture
def client(org, make_member, auth_client):
    return auth_client(make_member(org, owner=True), org)


@pytest.fixture
def setup(org, client):
    customer = client.post(
        "/api/v1/crm/customers/",
        {"name": "Karachi Retail", "payment_terms_days": 30},
        format="json",
    ).data
    tax = tax_rate(org, "10")
    chair = make_product(org, sku="CHAIR", name="Chair", sale_price=200, default_tax_rate=tax)
    install = make_product(org, sku="INSTALL", name="Installation", product_type="service")
    opening_stock(org, chair, "20", "50")
    return {"customer": customer, "chair": chair, "install": install}


def _order(client, setup, qty="10"):
    lines = [
        {"product": str(setup["chair"].pk), "quantity": qty},
        {"product": str(setup["install"].pk), "quantity": "2", "unit_price": "300"},
    ]
    r = client.post(
        f"{BASE}/orders/", {"customer": setup["customer"]["id"], "lines": lines}, format="json"
    )
    assert r.status_code == 201, r.data
    r = client.post(f"{BASE}/orders/{r.data['id']}/confirm/")
    assert r.status_code == 200, r.data
    return r.data


def _deliver(client, so, qty):
    r = client.post(
        f"{BASE}/orders/{so['id']}/deliver/",
        {"lines": [{"order_line": so["lines"][0]["id"], "quantity": qty}]},
        format="json",
    )
    assert r.status_code == 201, r.data
    return r.data


def _draft(client, setup, so, qty, line=0):
    return client.post(
        f"{BASE}/invoices/",
        {
            "customer": setup["customer"]["id"],
            "sales_order": so["id"],
            "lines": [{"order_line": so["lines"][line]["id"], "quantity": qty}],
        },
        format="json",
    )


def _post(client, inv_id):
    return client.post(f"{BASE}/invoices/{inv_id}/post/")


def _chair_line(so):
    return SalesOrderLine.objects.get(pk=so["lines"][0]["id"])


def test_invoice_exactly_delivered_quantity_posts_revenue_and_tax_only(org, client, setup):
    so = _order(client, setup)
    _deliver(client, so, "4")  # COGS 4 x 50 = 200 at delivery
    assert balance(org, "cogs") == D("200.00")
    moves = StockMovement.objects.count()
    r = _draft(client, setup, so, "4")
    assert r.status_code == 201, r.data
    r = _post(client, r.data["id"])
    assert r.status_code == 200, r.data
    assert ledger_lines(r.data["journal_entry"]["id"]) == {
        "1200": (D("880.00"), D(0)),  # AR = 800 + 10% tax
        "4000": (D(0), D("800.00")),  # revenue
        "2200": (D(0), D("80.00")),  # output tax
    }
    # Invoicing never moves stock or COGS again (COGS was posted at delivery).
    assert StockMovement.objects.count() == moves
    assert balance(org, "cogs") == D("200.00")
    ol = _chair_line(so)
    assert ol.quantity_invoiced == 4 and services.invoiceable_quantity(ol) == 0
    assert trial_balance_ok(org)


def test_invoice_exceeding_delivery_rejected_at_save(org, client, setup):
    so = _order(client, setup)
    _deliver(client, so, "3")
    r = _draft(client, setup, so, "5")
    assert r.status_code == 400
    err = r.data["error"]
    assert err["code"] == "invoice_exceeds_delivery"
    assert err["details"]["invoiceable"] == "3.0000"
    assert "only 3 delivered and not yet invoiced" in err["message"]
    assert not CustomerInvoice.objects.exists()
    assert balance(org, "receivable") == 0


def test_stock_line_without_any_delivery(org, client, setup):
    so = _order(client, setup)
    r = _draft(client, setup, so, "1")
    assert r.status_code == 400 and r.data["error"]["code"] == "invoice_exceeds_delivery"
    # "Invoice order" offers only the service line while nothing is delivered.
    r = client.post(f"{BASE}/orders/{so['id']}/create-invoice/", {}, format="json")
    assert r.status_code == 201
    assert [ln["product"]["id"] for ln in r.data["lines"]] == [str(setup["install"].pk)]
    # A stock product with no order line at all is refused too.
    r = client.post(
        f"{BASE}/invoices/",
        {
            "customer": setup["customer"]["id"],
            "lines": [{"product": str(setup["chair"].pk), "quantity": "1"}],
        },
        format="json",
    )
    assert r.status_code == 400 and r.data["error"]["code"] == "stock_invoice_requires_delivery"


def test_stock_line_without_delivery_rejected_at_post(org, make_member):
    """The posting service re-checks, so a draft created any other way cannot slip through."""
    user = make_member(org, owner=True)
    from apps.crm.models import Customer
    from apps.sales.models import CustomerInvoiceLine

    customer = Customer.objects.create(organization=org, code="C1", name="C")
    product = make_product(org)
    svc = make_product(org, sku="SVC", product_type="service")
    inv = services.save_invoice(
        organization=org,
        actor=user,
        data={"customer": customer, "lines": [{"product": svc, "quantity": 1, "unit_price": 10}]},
    )
    CustomerInvoiceLine.objects.filter(invoice=inv).update(product=product)
    from apps.core.exceptions import BusinessRuleViolation

    with pytest.raises(BusinessRuleViolation) as exc:
        services.post_invoice(organization=org, actor=user, invoice_id=inv.pk)
    assert exc.value.code == "stock_invoice_requires_delivery"


def test_partial_delivery_and_multiple_partial_invoices(org, client, setup):
    so = _order(client, setup, qty="10")
    _deliver(client, so, "6")
    first = _draft(client, setup, so, "2")
    assert _post(client, first.data["id"]).status_code == 200
    second = _draft(client, setup, so, "3")
    assert _post(client, second.data["id"]).status_code == 200
    assert services.invoiceable_quantity(_chair_line(so)) == 1
    # Only 1 left; 2 is refused.
    r = _draft(client, setup, so, "2")
    assert r.status_code == 400 and r.data["error"]["details"]["invoiceable"] == "1.0000"
    # Deliver more, then the remainder becomes invoiceable.
    _deliver(client, so, "4")
    third = _draft(client, setup, so, "5")
    assert third.status_code == 201, third.data
    assert _post(client, third.data["id"]).status_code == 200
    ol = _chair_line(so)
    assert ol.quantity_delivered == 10 and ol.quantity_invoiced == 10
    assert balance(org, "receivable") == D("2200.00")  # 10 x 200 + 10% tax
    assert trial_balance_ok(org)


def test_duplicate_invoice_drafts_cannot_both_post(org, client, setup):
    so = _order(client, setup)
    _deliver(client, so, "3")
    a = _draft(client, setup, so, "3")
    b = _draft(client, setup, so, "3")  # both valid as drafts
    assert a.status_code == b.status_code == 201
    assert _post(client, a.data["id"]).status_code == 200
    r = _post(client, b.data["id"])
    assert r.status_code == 409
    assert r.data["error"]["code"] == "invoice_exceeds_delivery"
    assert r.data["error"]["details"]["invoiceable"] == "0.0000"
    assert CustomerInvoice.objects.get(pk=b.data["id"]).status == "draft"
    # Re-posting an already posted invoice is refused as well.
    assert _post(client, a.data["id"]).status_code == 409
    assert _chair_line(so).quantity_invoiced == 3


def test_same_order_line_twice_on_one_invoice(org, client, setup):
    so = _order(client, setup)
    _deliver(client, so, "3")
    r = client.post(
        f"{BASE}/invoices/",
        {
            "customer": setup["customer"]["id"],
            "sales_order": so["id"],
            "lines": [
                {"order_line": so["lines"][0]["id"], "quantity": "2"},
                {"order_line": so["lines"][0]["id"], "quantity": "2"},
            ],
        },
        format="json",
    )
    assert r.status_code == 201
    r = _post(client, r.data["id"])
    assert r.status_code == 409 and r.data["error"]["code"] == "invoice_exceeds_delivery"
    assert _chair_line(so).quantity_invoiced == 0  # whole posting rolled back


def test_returned_goods_are_not_invoiceable(org, client, setup):
    so = _order(client, setup)
    d = _deliver(client, so, "4")
    r = client.post(
        f"{BASE}/deliveries/{d['id']}/return/",
        {"reason": "Damaged", "lines": [{"delivery_line": d["lines"][0]["id"], "quantity": "1"}]},
        format="json",
    )
    assert r.status_code == 201, r.data
    assert services.invoiceable_quantity(_chair_line(so)) == 3
    assert _draft(client, setup, so, "4").status_code == 400
    r = _draft(client, setup, so, "3")
    assert _post(client, r.data["id"]).status_code == 200


def test_service_items_keep_existing_rules(org, client, setup):
    so = _order(client, setup)
    # Service on an order: invoiceable up to ordered quantity without any delivery.
    r = _draft(client, setup, so, "2", line=1)
    assert r.status_code == 201, r.data
    assert _post(client, r.data["id"]).status_code == 200
    r = _draft(client, setup, so, "1", line=1)
    assert r.status_code == 400 and r.data["error"]["code"] == "invoice_exceeds_order"
    # Direct service invoice without an order.
    r = client.post(
        f"{BASE}/invoices/",
        {
            "customer": setup["customer"]["id"],
            "lines": [{"product": str(setup["install"].pk), "quantity": "3", "unit_price": "100"}],
        },
        format="json",
    )
    assert r.status_code == 201
    r = _post(client, r.data["id"])
    assert r.status_code == 200 and r.data["grand_total"] == "300.00"


def test_decisions_endpoint_reports_d11_d12_approved(client):
    r = client.get("/api/v1/meta/decisions/")
    assert r.status_code == 200
    assert {(d["id"], d["status"]) for d in r.data["results"]} >= {
        ("D11", "approved"),
        ("D12", "approved"),
    }


@pytest.mark.django_db(transaction=True)
def test_concurrent_invoices_cannot_exceed_delivered(make_member):
    org = OrganizationFactory()
    user = make_member(org, owner=True)
    from apps.crm.models import Customer

    customer = Customer.objects.create(organization=org, code="C1", name="C")
    product = make_product(org)
    opening_stock(org, product, "100", "10")
    so = services.save_sales_order(
        organization=org,
        actor=user,
        data={
            "customer": customer,
            "lines": [{"product": product, "quantity": 10, "unit_price": 20}],
        },
    )
    services.confirm_sales_order(organization=org, actor=user, order_id=so.pk)
    line = so.lines.get()
    d = services.create_delivery(
        organization=org,
        actor=user,
        order_id=so.pk,
        data={"lines": [{"order_line": line, "quantity": 5}]},
    )
    services.post_delivery(organization=org, actor=user, delivery_id=d.pk)
    line.refresh_from_db()
    drafts = [
        services.save_invoice(
            organization=org,
            actor=user,
            data={
                "customer": customer,
                "sales_order": so,
                "lines": [{"order_line": line, "quantity": 3}],
            },
        )
        for _ in range(4)
    ]  # 4 x 3 = 12 against 5 delivered

    results = race(
        4, lambda i: services.post_invoice(organization=org, actor=user, invoice_id=drafts[i].pk)
    )
    ok = [r for r in results if isinstance(r, CustomerInvoice)]
    assert len(ok) == 1, results
    assert all(getattr(e, "code", "") == "invoice_exceeds_delivery" for e in results if e not in ok)
    line.refresh_from_db()
    assert line.quantity_invoiced == 3
    assert balance(org, "receivable") == D("60.00")
    assert trial_balance_ok(org)
