"""Sales: order -> partial deliveries (COGS) -> invoices (AR/revenue/tax) -> returns, credits, payments."""

from __future__ import annotations

from decimal import Decimal

import pytest

from apps.audit.models import AuditLog
from apps.finance.models import JournalEntry
from apps.idempotency.models import IdempotencyRecord
from apps.inventory.models import StockLevel, StockMovement
from apps.inventory.selectors import inventory_reconciliation
from apps.sales import services
from apps.sales.models import CustomerInvoice, CustomerPayment, Delivery, SalesOrder
from tests.factories import OrganizationFactory
from tests.flows import (
    balance,
    ledger_lines,
    opening_stock,
    payment_method,
    race,
    tax_rate,
    trial_balance_ok,
)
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
        {"name": "Lahore Traders", "payment_terms_days": 15},
        format="json",
    ).data
    tax = tax_rate(org, "10")
    chair = make_product(org, sku="CHAIR", name="Chair", sale_price=200, default_tax_rate=tax)
    install = make_product(org, sku="INSTALL", name="Installation", product_type="service")
    opening_stock(org, chair, "10", "50")
    return {"customer": customer, "chair": chair, "install": install, "tax": tax}


def _order(client, setup, qty="8", service=True):
    lines = [{"product": str(setup["chair"].pk), "quantity": qty}]
    if service:
        lines.append({"product": str(setup["install"].pk), "quantity": "1", "unit_price": "300"})
    r = client.post(
        f"{BASE}/orders/", {"customer": setup["customer"]["id"], "lines": lines}, format="json"
    )
    assert r.status_code == 201, r.data
    r = client.post(f"{BASE}/orders/{r.data['id']}/confirm/")
    assert r.status_code == 200, r.data
    return r.data


def _deliver(client, so, qty, line=0, key=None):
    headers = {"HTTP_IDEMPOTENCY_KEY": key} if key else {}
    return client.post(
        f"{BASE}/orders/{so['id']}/deliver/",
        {"lines": [{"order_line": so["lines"][line]["id"], "quantity": qty}]},
        format="json",
        **headers,
    )


def _invoice_from_order(client, so):
    r = client.post(f"{BASE}/orders/{so['id']}/create-invoice/", {}, format="json")
    assert r.status_code == 201, r.data
    return r.data


def _post_invoice(client, inv, key=None):
    headers = {"HTTP_IDEMPOTENCY_KEY": key} if key else {}
    return client.post(f"{BASE}/invoices/{inv['id']}/post/", **headers)


def test_order_uses_product_price_and_tax(client, setup):
    so = _order(client, setup)
    chair, install = so["lines"]
    assert chair["unit_price"] == "200.0000" and chair["tax_percent"] == "10.0000"
    assert chair["is_stock"] is True and install["is_stock"] is False
    assert so["subtotal"] == "1900.00" and so["tax_total"] == "160.00"
    assert so["number"].startswith("SO-")
    assert install["quantity_invoiceable"] == "1.0000" and chair["quantity_invoiceable"] == "0.0000"


def test_full_sales_flow(org, client, setup):
    so = _order(client, setup)

    # Partial delivery 1: 3 chairs at average cost 50 -> COGS 150.
    d1 = _deliver(client, so, "3")
    assert d1.status_code == 201, d1.data
    assert d1.data["number"].startswith("DN-") and d1.data["cost_total"] == "150.00"
    assert ledger_lines(d1.data["journal_entry"]["id"]) == {
        "5000": (D("150.00"), D(0)),
        "1300": (D(0), D("150.00")),
    }
    # The average cost changes between deliveries; each delivery uses the cost at that moment.
    from django.db import transaction

    from tests.flows import _opening

    with transaction.atomic():
        _opening(org, setup["chair"], "7", "80")  # (7*50 + 7*80) / 14 = 65
    d2 = _deliver(client, so, "2")
    assert d2.data["cost_total"] == "130.00"
    assert balance(org, "cogs") == D("280.00")

    # Invoice what is delivered + the service line. No stock or COGS on the invoice.
    inv = _invoice_from_order(client, so)
    assert [(ln["quantity"], ln["unit_price"]) for ln in inv["lines"]] == [
        ("5.0000", "200.0000"),
        ("1.0000", "300.0000"),
    ]
    stock_moves = StockMovement.objects.count()
    r = _post_invoice(client, inv)
    assert r.status_code == 200, r.data
    inv = r.data
    assert inv["number"].startswith("INV-") and inv["grand_total"] == "1400.00"
    assert ledger_lines(inv["journal_entry"]["id"]) == {
        "1200": (D("1400.00"), D(0)),
        "4000": (D(0), D("1000.00")),
        "4100": (D(0), D("300.00")),
        "2200": (D(0), D("100.00")),
    }
    assert StockMovement.objects.count() == stock_moves
    assert balance(org, "cogs") == D("280.00")
    detail = client.get(f"{BASE}/orders/{so['id']}/").data
    assert detail["lines"][0]["quantity_invoiced"] == "5.0000"
    assert detail["lines"][0]["quantity_invoiceable"] == "0.0000"

    # Return 2 chairs from the first delivery: back in at the original 50, not today's 65.
    dl1 = d1.data["lines"][0]["id"]
    r = client.post(
        f"{BASE}/deliveries/{d1.data['id']}/return/",
        {"reason": "Damaged in transit", "lines": [{"delivery_line": dl1, "quantity": "2"}]},
        format="json",
    )
    assert r.status_code == 201, r.data
    ret = r.data
    assert ret["number"].startswith("RET-") and ret["value_total"] == "100.00"
    assert ledger_lines(ret["journal_entry"]["id"]) == {
        "1300": (D("100.00"), D(0)),
        "5000": (D(0), D("100.00")),
    }
    assert balance(org, "cogs") == D("180.00")
    level = StockLevel.objects.get(product=setup["chair"])
    assert level.quantity_on_hand == 14  # 10 - 3 + 7 - 2 + 2

    # Credit note for the 2 returned chairs.
    il = inv["lines"][0]["id"]
    too_many = client.post(
        f"{BASE}/invoices/{inv['id']}/credit/",
        {"reason": "Return", "lines": [{"invoice_line": il, "quantity": "3"}]},
        format="json",
    )
    assert too_many.status_code == 409
    assert too_many.data["error"]["code"] == "credit_exceeds_return"
    r = client.post(
        f"{BASE}/invoices/{inv['id']}/credit/",
        {"reason": "Return", "lines": [{"invoice_line": il, "quantity": "2"}]},
        format="json",
    )
    assert r.status_code == 201, r.data
    cn = r.data
    assert cn["number"].startswith("CN-") and cn["grand_total"] == "440.00"
    assert ledger_lines(cn["journal_entry"]["id"]) == {
        "4000": (D("400.00"), D(0)),
        "2200": (D("40.00"), D(0)),
        "1200": (D(0), D("440.00")),
    }
    inv = client.get(f"{BASE}/invoices/{inv['id']}/").data
    assert inv["amount_due"] == "960.00" and inv["amount_credited"] == "440.00"

    # The 2 returned chairs can be delivered again and invoiced again.
    detail = client.get(f"{BASE}/orders/{so['id']}/").data
    assert detail["lines"][0]["quantity_returned"] == "2.0000"
    assert detail["lines"][0]["quantity_invoiced"] == "3.0000"

    # Payments: partial then full.
    method = payment_method(org)
    pay = {
        "customer": setup["customer"]["id"],
        "payment_method": str(method.pk),
        "amount": "500",
        "allocations": [{"invoice": inv["id"], "amount": "500"}],
    }
    r = client.post(f"{BASE}/payments/", pay, format="json")
    assert r.status_code == 201, r.data
    assert r.data["number"].startswith("RCT-")
    assert client.get(f"{BASE}/invoices/{inv['id']}/").data["payment_status"] == "partial"
    over = {**pay, "amount": "461", "allocations": [{"invoice": inv["id"], "amount": "461"}]}
    r = client.post(f"{BASE}/payments/", over, format="json")
    assert r.status_code == 409 and r.data["error"]["code"] == "payment_exceeds_due"
    rest = {**pay, "amount": "460", "allocations": [{"invoice": inv["id"], "amount": "460"}]}
    assert client.post(f"{BASE}/payments/", rest, format="json").status_code == 201
    inv = client.get(f"{BASE}/invoices/{inv['id']}/").data
    assert inv["payment_status"] == "paid" and inv["amount_due"] == "0.00"
    assert len(inv["payments"]) == 2 and len(inv["credit_notes"]) == 1

    # Every subledger agrees with the general ledger.
    assert balance(org, "receivable") == 0
    rec = client.get(f"{BASE}/reports/receivables-reconciliation/").data
    assert rec["reconciled"] and rec["ledger_balance"] == 0
    assert inventory_reconciliation(org)["reconciled"]
    assert trial_balance_ok(org)
    actions = set(
        AuditLog.objects.filter(organization=org, action__startswith="sales.").values_list(
            "action", flat=True
        )
    )
    assert {
        "sales.order_confirmed",
        "sales.delivery_completed",
        "sales.invoice_posted",
        "sales.return_received",
        "sales.credit_note_posted",
        "sales.payment_recorded",
    } <= actions


def test_partial_invoices(client, setup):
    so = _order(client, setup, service=False)
    _deliver(client, so, "5")
    r = client.post(
        f"{BASE}/invoices/",
        {
            "customer": setup["customer"]["id"],
            "sales_order": so["id"],
            "lines": [{"order_line": so["lines"][0]["id"], "quantity": "2"}],
        },
        format="json",
    )
    assert r.status_code == 201, r.data
    assert _post_invoice(client, r.data).status_code == 200
    second = _invoice_from_order(client, so)
    assert [ln["quantity"] for ln in second["lines"]] == ["3.0000"]
    assert _post_invoice(client, second).status_code == 200
    r = client.post(f"{BASE}/orders/{so['id']}/create-invoice/", {}, format="json")
    assert r.status_code == 409 and r.data["error"]["code"] == "nothing_to_invoice"
    _deliver(client, so, "3")
    third = _invoice_from_order(client, so)
    assert _post_invoice(client, third).status_code == 200
    assert SalesOrder.objects.get(pk=so["id"]).status == "closed"


def test_delivery_limits_roll_back(org, client, setup):
    so = _order(client, setup, qty="12", service=False)
    r = _deliver(client, so, "11")  # only 10 on hand
    assert r.status_code == 409 and r.data["error"]["code"] == "insufficient_stock"
    assert not Delivery.objects.filter(organization=org).exists()
    assert not JournalEntry.objects.filter(source_type="delivery").exists()
    assert _deliver(client, so, "10").status_code == 201
    r = _deliver(client, so, "3")
    assert r.status_code == 409 and r.data["error"]["code"] in (
        "delivery_exceeds_order",
        "insufficient_stock",
    )
    service_line = _order(client, setup)
    r = _deliver(client, service_line, "1", line=1)
    assert r.status_code == 400


def test_return_limits(client, setup):
    so = _order(client, setup, service=False)
    d = _deliver(client, so, "2").data
    body = {
        "reason": "Wrong colour",
        "lines": [{"delivery_line": d["lines"][0]["id"], "quantity": "3"}],
    }
    r = client.post(f"{BASE}/deliveries/{d['id']}/return/", body, format="json")
    assert r.status_code == 409 and r.data["error"]["code"] == "return_exceeds_delivery"
    no_reason = {**body, "reason": ""}
    assert (
        client.post(f"{BASE}/deliveries/{d['id']}/return/", no_reason, format="json").status_code
        == 400
    )


def test_credit_note_limited_to_open_balance(org, client, setup):
    so = _order(client, setup)
    inv = _invoice_from_order(client, so)  # only the service line is invoiceable
    inv = _post_invoice(client, inv).data
    pay = {
        "customer": setup["customer"]["id"],
        "payment_method": str(payment_method(org).pk),
        "amount": "300",
        "allocations": [{"invoice": inv["id"], "amount": "300"}],
    }
    assert client.post(f"{BASE}/payments/", pay, format="json").status_code == 201
    r = client.post(
        f"{BASE}/invoices/{inv['id']}/credit/",
        {"reason": "Discount", "lines": [{"invoice_line": inv["lines"][0]["id"], "quantity": "1"}]},
        format="json",
    )
    assert r.status_code == 409 and r.data["error"]["code"] == "credit_exceeds_balance"


def test_duplicate_posting_is_rejected_and_idempotent_retry_replays(org, client, setup):
    so = _order(client, setup, service=False)
    d1 = _deliver(client, so, "2", key="dn-1")
    d1_again = _deliver(client, so, "2", key="dn-1")
    assert d1_again["Idempotent-Replayed"] == "true" and d1_again.data["id"] == d1.data["id"]
    assert Delivery.objects.filter(organization=org).count() == 1
    assert StockLevel.objects.get(product=setup["chair"]).quantity_on_hand == 8

    inv = _invoice_from_order(client, so)
    first = _post_invoice(client, inv, key="post-inv")
    replay = _post_invoice(client, inv, key="post-inv")
    assert first.status_code == replay.status_code == 200
    assert replay.data["number"] == first.data["number"]
    plain_retry = _post_invoice(client, inv)
    assert plain_retry.status_code == 409 and plain_retry.data["error"]["code"] == "already_posted"
    assert JournalEntry.objects.filter(source_type="customer_invoice").count() == 1

    # The same key on a different request is refused, never silently replayed.
    r = _deliver(client, so, "1", key="post-inv")
    assert r.status_code == 422


def test_idempotency_key_in_progress_and_expiry(org, client, setup, settings):
    import datetime as dt

    from django.utils import timezone

    so = _order(client, setup, service=False)
    body_url = f"{BASE}/orders/{so['id']}/deliver/"
    body = {"lines": [{"order_line": so["lines"][0]["id"], "quantity": "1"}]}
    r = client.post(body_url, body, format="json", HTTP_IDEMPOTENCY_KEY="k1")
    rec = IdempotencyRecord.objects.get(key="k1")
    # Same request still in progress -> 409 request_in_progress.
    rec.status = IdempotencyRecord.Status.IN_PROGRESS
    rec.save()
    r = client.post(body_url, body, format="json", HTTP_IDEMPOTENCY_KEY="k1")
    assert r.status_code == 409 and r.data["error"]["code"] == "request_in_progress"
    # An expired key is treated as new.
    IdempotencyRecord.objects.filter(key="k1").update(
        created_at=timezone.now() - dt.timedelta(hours=settings.IDEMPOTENCY_TTL_HOURS + 1)
    )
    r = client.post(body_url, body, format="json", HTTP_IDEMPOTENCY_KEY="k1")
    assert r.status_code == 201 and "Idempotent-Replayed" not in r
    long_key = client.post(body_url, body, format="json", HTTP_IDEMPOTENCY_KEY="x" * 300)
    assert long_key.status_code == 400


@pytest.mark.django_db(transaction=True)
def test_concurrent_deliveries_cannot_overdeliver(make_member):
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
            "lines": [{"product": product, "quantity": 5, "unit_price": 20}],
        },
    )
    services.confirm_sales_order(organization=org, actor=user, order_id=so.pk)
    line = so.lines.get()

    def deliver(_):
        d = services.create_delivery(
            organization=org,
            actor=user,
            order_id=so.pk,
            data={"lines": [{"order_line": line, "quantity": 5}]},
        )
        return services.post_delivery(organization=org, actor=user, delivery_id=d.pk)

    results = race(4, deliver)
    ok = [r for r in results if isinstance(r, Delivery)]
    assert len(ok) == 1, results
    assert all(getattr(e, "code", "") == "delivery_exceeds_order" for e in results if e not in ok)
    assert StockLevel.objects.get(product=product).quantity_on_hand == 95
    assert balance(org, "cogs") == D("50.00")


@pytest.mark.django_db(transaction=True)
def test_concurrent_payments_cannot_overpay(make_member):
    org = OrganizationFactory()
    user = make_member(org, owner=True)
    from apps.crm.models import Customer

    customer = Customer.objects.create(organization=org, code="C1", name="C")
    svc = make_product(org, product_type="service")
    inv = services.save_invoice(
        organization=org,
        actor=user,
        data={"customer": customer, "lines": [{"product": svc, "quantity": 1, "unit_price": 100}]},
    )
    services.post_invoice(organization=org, actor=user, invoice_id=inv.pk)
    method = payment_method(org)

    def pay(_):
        return services.record_customer_payment(
            organization=org,
            actor=user,
            data={
                "customer": customer,
                "payment_method": method,
                "amount": 60,
                "allocations": [{"invoice": inv.pk, "amount": 60}],
            },
        )

    results = race(3, pay)
    assert len([r for r in results if isinstance(r, CustomerPayment)]) == 1, results
    inv.refresh_from_db()
    assert inv.amount_paid == 60 and balance(org, "receivable") == D("40.00")


@pytest.mark.django_db(transaction=True)
def test_concurrent_invoice_posting_posts_once(make_member):
    org = OrganizationFactory()
    user = make_member(org, owner=True)
    from apps.crm.models import Customer

    customer = Customer.objects.create(organization=org, code="C1", name="C")
    svc = make_product(org, product_type="service")
    inv = services.save_invoice(
        organization=org,
        actor=user,
        data={"customer": customer, "lines": [{"product": svc, "quantity": 1, "unit_price": 100}]},
    )
    results = race(
        3, lambda _: services.post_invoice(organization=org, actor=user, invoice_id=inv.pk)
    )
    assert len([r for r in results if isinstance(r, CustomerInvoice)]) == 1
    assert all(
        getattr(e, "code", "") == "already_posted" for e in results if isinstance(e, Exception)
    )
    assert JournalEntry.objects.filter(source_type="customer_invoice").count() == 1
    assert balance(org, "receivable") == D("100.00")


def test_permissions_by_role(org, make_member, auth_client, client, setup):
    rep = auth_client(make_member(org, roles=["Sales Rep"]), org)
    r = rep.post(
        f"{BASE}/orders/",
        {
            "customer": setup["customer"]["id"],
            "lines": [{"product": str(setup["chair"].pk), "quantity": "2"}],
        },
        format="json",
    )
    assert r.status_code == 201
    assert rep.post(f"{BASE}/orders/{r.data['id']}/confirm/").status_code == 200
    so = client.get(f"{BASE}/orders/{r.data['id']}/").data
    assert _deliver(rep, so, "1").status_code == 403
    stock = auth_client(make_member(org, roles=["Inventory Manager"]), org)
    assert _deliver(stock, so, "2").status_code == 201
    assert (
        rep.post(f"{BASE}/orders/{so['id']}/create-invoice/", {}, format="json").status_code == 403
    )
    accountant = auth_client(make_member(org, roles=["Accountant"]), org)
    inv = accountant.post(f"{BASE}/orders/{so['id']}/create-invoice/", {}, format="json")
    assert inv.status_code == 201
    assert _post_invoice(rep, inv.data).status_code == 403
    assert _post_invoice(accountant, inv.data).status_code == 200
    assert (
        accountant.post(f"{BASE}/orders/{so['id']}/deliver/", {}, format="json").status_code == 403
    )
    assert rep.get(f"{BASE}/reports/receivables-reconciliation/").status_code == 403


def test_cancel_and_drafts(client, setup):
    so = _order(client, setup, service=False)
    assert client.delete(f"{BASE}/orders/{so['id']}/").status_code == 409
    _deliver(client, so, "1")
    r = client.post(f"{BASE}/orders/{so['id']}/cancel/")
    assert r.status_code == 409 and r.data["error"]["code"] == "order_in_progress"
    so2 = _order(client, setup)
    assert client.post(f"{BASE}/orders/{so2['id']}/cancel/").data["status"] == "cancelled"
    r = client.post(f"{BASE}/orders/{so2['id']}/deliver/", {"lines": []}, format="json")
    assert r.status_code == 409
    draft = client.post(
        f"{BASE}/orders/",
        {
            "customer": setup["customer"]["id"],
            "lines": [{"description": "Consulting", "quantity": "1", "unit_price": "10"}],
        },
        format="json",
    ).data
    r = client.put(
        f"{BASE}/orders/{draft['id']}/",
        {
            "customer": setup["customer"]["id"],
            "lines": [{"description": "Consulting", "quantity": "2", "unit_price": "10"}],
        },
        format="json",
    )
    assert r.data["grand_total"] == "20.00"
    assert client.delete(f"{BASE}/orders/{draft['id']}/").status_code == 204
    lists = [
        client.get(f"{BASE}/{p}/").status_code
        for p in ("deliveries", "returns", "invoices", "credit-notes", "payments")
    ]
    assert lists == [200] * 5
