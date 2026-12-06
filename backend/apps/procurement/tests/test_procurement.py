"""Procurement: PO -> partial receipts -> bills (three-way match) -> payments, end to end."""

from __future__ import annotations

from decimal import Decimal

import pytest

from apps.audit.models import AuditLog
from apps.finance.models import Account, JournalEntry
from apps.inventory.models import StockLevel, StockMovement
from apps.inventory.selectors import inventory_reconciliation
from apps.procurement import services
from apps.procurement.models import GoodsReceipt, PurchaseOrder, SupplierBill, SupplierPayment
from tests.factories import OrganizationFactory
from tests.flows import balance, ledger_lines, opening_stock, payment_method, race, tax_rate
from tests.isolation import make_product

D = Decimal
pytestmark = pytest.mark.django_db
BASE = "/api/v1/procurement"


@pytest.fixture
def org():
    return OrganizationFactory()


@pytest.fixture
def owner(org, make_member):
    return make_member(org, owner=True)


@pytest.fixture
def client(org, owner, auth_client):
    return auth_client(owner, org)


@pytest.fixture
def setup(org, client):
    supplier = client.post(
        f"{BASE}/suppliers/", {"name": "Karachi Steel", "payment_terms_days": 30}, format="json"
    ).data
    product = make_product(org, sku="BOLT", name="Bolt")
    rent = Account.objects.get(organization=org, code="6100")
    tax = tax_rate(org, "10")
    return {"supplier": supplier, "product": product, "rent": rent, "tax": tax}


def _po(client, setup, qty="10", cost="100", with_expense=True):
    lines = [
        {
            "product": str(setup["product"].pk),
            "quantity": qty,
            "unit_cost": cost,
            "tax_rate": str(setup["tax"].pk),
        }
    ]
    if with_expense:
        lines.append(
            {
                "expense_account": str(setup["rent"].pk),
                "description": "Warehouse rent",
                "quantity": "1",
                "unit_cost": "500",
            }
        )
    r = client.post(
        f"{BASE}/orders/", {"supplier": setup["supplier"]["id"], "lines": lines}, format="json"
    )
    assert r.status_code == 201, r.data
    po = r.data
    r = client.post(f"{BASE}/orders/{po['id']}/confirm/")
    assert r.status_code == 200, r.data
    return r.data


def _receive(client, po, qty, line=0, key=None):
    headers = {"HTTP_IDEMPOTENCY_KEY": key} if key else {}
    return client.post(
        f"{BASE}/orders/{po['id']}/receive/",
        {"lines": [{"order_line": po["lines"][line]["id"], "quantity": qty}]},
        format="json",
        **headers,
    )


def test_supplier_codes_and_archive(client):
    a = client.post(f"{BASE}/suppliers/", {"name": "A"}, format="json").data
    b = client.post(f"{BASE}/suppliers/", {"name": "B"}, format="json").data
    assert (a["code"], b["code"]) == ("SUP-00001", "SUP-00002")
    dup = client.post(f"{BASE}/suppliers/", {"name": "C", "code": "SUP-00001"}, format="json")
    assert dup.status_code == 400
    assert client.post(f"{BASE}/suppliers/{a['id']}/archive/").data["is_active"] is False
    assert [s["name"] for s in client.get(f"{BASE}/suppliers/").data["results"]] == ["B"]
    assert client.post(f"{BASE}/suppliers/{a['id']}/restore/").data["is_active"] is True


def test_order_totals_edit_and_delete_draft(client, setup):
    r = client.post(
        f"{BASE}/orders/",
        {
            "supplier": setup["supplier"]["id"],
            "lines": [
                {
                    "product": str(setup["product"].pk),
                    "quantity": "3",
                    "unit_cost": "33.335",
                    "tax_rate": str(setup["tax"].pk),
                }
            ],
        },
        format="json",
    )
    assert r.status_code == 201
    po = r.data
    # 3 x 33.335 = 100.005 -> 100.01 (half up); tax 10% = 10.00
    assert (po["subtotal"], po["tax_total"], po["grand_total"]) == ("100.01", "10.00", "110.01")
    assert po["number"] == "" and po["status"] == "draft"
    r = client.put(
        f"{BASE}/orders/{po['id']}/",
        {
            "supplier": setup["supplier"]["id"],
            "lines": [{"product": str(setup["product"].pk), "quantity": "2", "unit_cost": "5"}],
        },
        format="json",
    )
    assert r.data["grand_total"] == "10.00" and len(r.data["lines"]) == 1
    bad = client.post(
        f"{BASE}/orders/",
        {
            "supplier": setup["supplier"]["id"],
            "lines": [{"description": "x", "quantity": "1", "unit_cost": "5"}],
        },
        format="json",
    )
    assert bad.status_code == 400 and "expense_account" in bad.data["error"]["field_errors"]
    assert client.delete(f"{BASE}/orders/{po['id']}/").status_code == 204
    confirmed = _po(client, setup)
    assert confirmed["number"].startswith("PO-")
    assert client.delete(f"{BASE}/orders/{confirmed['id']}/").status_code == 409
    assert (
        client.put(
            f"{BASE}/orders/{confirmed['id']}/",
            {
                "supplier": setup["supplier"]["id"],
                "lines": [{"product": str(setup["product"].pk), "quantity": "1", "unit_cost": "1"}],
            },
            format="json",
        ).status_code
        == 409
    )


def test_full_purchase_flow_partial_receipts_bills_and_payments(org, client, setup):
    opening_stock(org, setup["product"], "10", "70")  # average starts at 70
    po = _po(client, setup)

    # Two partial receipts: 4 then 6.
    r1 = _receive(client, po, "4")
    assert r1.status_code == 201, r1.data
    assert r1.data["number"].startswith("GRN-") and r1.data["lines"][0]["value"] == "400.00"
    lines = ledger_lines(r1.data["journal_entry"]["id"])
    assert lines == {"1300": (D("400.00"), D(0)), "2050": (D(0), D("400.00"))}
    assert balance(org, "grni") == D("400.00")
    r2 = _receive(client, po, "6")
    assert r2.status_code == 201
    # Weighted average: (10*70 + 10*100) / 20 = 85
    level = StockLevel.objects.get(product=setup["product"])
    assert level.quantity_on_hand == 20 and level.average_cost == D("85")
    detail = client.get(f"{BASE}/orders/{po['id']}/").data
    assert detail["lines"][0]["quantity_received"] == "10.0000"
    assert len(detail["receipts"]) == 2

    # Partial bill: 3 of the first receipt, at the received cost.
    rl1 = r1.data["lines"][0]["id"]
    r = client.post(
        f"{BASE}/bills/",
        {
            "supplier": setup["supplier"]["id"],
            "purchase_order": po["id"],
            "supplier_reference": "KS-1001",
            "lines": [{"receipt_line": rl1, "quantity": "3"}],
        },
        format="json",
    )
    assert r.status_code == 201, r.data
    bill1 = r.data
    assert bill1["lines"][0]["unit_cost"] == "100.0000"
    assert bill1["lines"][0]["tax_percent"] == "10.0000"  # copied from the PO line
    r = client.post(f"{BASE}/bills/{bill1['id']}/post/")
    assert r.status_code == 200, r.data
    bill1 = r.data
    assert bill1["number"].startswith("BILL-") and bill1["grand_total"] == "330.00"
    lines = ledger_lines(bill1["journal_entry"]["id"])
    assert lines == {
        "2050": (D("300.00"), D(0)),
        "1400": (D("30.00"), D(0)),
        "2000": (D(0), D("330.00")),
    }
    assert balance(org, "grni") == D("700.00")

    # Bill the rest from the order (remaining receipt qty + the expense line).
    r = client.post(
        f"{BASE}/orders/{po['id']}/create-bill/", {"supplier_reference": "KS-1002"}, format="json"
    )
    assert r.status_code == 201, r.data
    bill2 = r.data
    assert sorted(ln["quantity"] for ln in bill2["lines"]) == ["1.0000", "1.0000", "6.0000"]
    r = client.post(f"{BASE}/bills/{bill2['id']}/post/")
    assert r.status_code == 200, r.data
    bill2 = r.data
    # 700 GRNI + 70 tax + 500 rent
    assert bill2["grand_total"] == "1270.00"
    assert balance(org, "grni") == 0
    assert balance(org, "payable") == D("1600.00")
    assert PurchaseOrder.objects.get(pk=po["id"]).status == "closed"
    nothing = client.post(f"{BASE}/orders/{po['id']}/create-bill/", {}, format="json")
    assert nothing.status_code == 409 and nothing.data["error"]["code"] == "nothing_to_bill"

    # Payments: partial then the rest, each allocated to bills.
    method = payment_method(org)
    r = client.post(
        f"{BASE}/payments/",
        {
            "supplier": setup["supplier"]["id"],
            "payment_method": str(method.pk),
            "amount": "500",
            "allocations": [
                {"bill": bill1["id"], "amount": "330"},
                {"bill": bill2["id"], "amount": "170"},
            ],
        },
        format="json",
    )
    assert r.status_code == 201, r.data
    assert r.data["number"].startswith("SPAY-")
    b1 = client.get(f"{BASE}/bills/{bill1['id']}/").data
    b2 = client.get(f"{BASE}/bills/{bill2['id']}/").data
    assert (b1["payment_status"], b2["payment_status"]) == ("paid", "partial")
    assert b2["amount_due"] == "1100.00" and len(b2["payments"]) == 1
    over = client.post(
        f"{BASE}/payments/",
        {
            "supplier": setup["supplier"]["id"],
            "payment_method": str(method.pk),
            "amount": "1100.01",
            "allocations": [{"bill": bill2["id"], "amount": "1100.01"}],
        },
        format="json",
    )
    assert over.status_code == 409 and over.data["error"]["code"] == "payment_exceeds_due"
    assert balance(org, "payable") == D("1100.00")

    rec = client.get(f"{BASE}/reports/payables-reconciliation/").data
    assert rec["payables"]["reconciled"] and rec["grni"]["reconciled"]
    assert rec["payables"]["ledger_balance"] == D("1100.00")
    assert inventory_reconciliation(org)["reconciled"]
    actions = set(
        AuditLog.objects.filter(organization=org, action__startswith="procurement.").values_list(
            "action", flat=True
        )
    )
    assert {
        "procurement.order_confirmed",
        "procurement.goods_received",
        "procurement.bill_posted",
        "procurement.payment_recorded",
    } <= actions


def test_receipt_cannot_exceed_order_and_rolls_back(org, client, setup):
    po = _po(client, setup, qty="5", with_expense=False)
    assert _receive(client, po, "3").status_code == 201
    r = _receive(client, po, "3")
    assert r.status_code == 409 and r.data["error"]["code"] == "receipt_exceeds_order"
    assert r.data["error"]["details"]["open"] == "2.0000"
    assert GoodsReceipt.objects.filter(organization=org).count() == 1  # failed one rolled back
    assert StockLevel.objects.get(product=setup["product"]).quantity_on_hand == 3
    not_confirmed = client.post(
        f"{BASE}/orders/",
        {
            "supplier": setup["supplier"]["id"],
            "lines": [{"product": str(setup["product"].pk), "quantity": "1", "unit_cost": "1"}],
        },
        format="json",
    ).data
    r = client.post(
        f"{BASE}/orders/{not_confirmed['id']}/receive/",
        {"lines": [{"order_line": not_confirmed["lines"][0]["id"], "quantity": "1"}]},
        format="json",
    )
    assert r.status_code == 409 and r.data["error"]["code"] == "invalid_state_transition"


def test_bill_cannot_exceed_received_quantity(client, setup):
    po = _po(client, setup, with_expense=False)
    rec = _receive(client, po, "4").data
    rl = rec["lines"][0]["id"]
    bill = client.post(
        f"{BASE}/bills/",
        {"supplier": setup["supplier"]["id"], "lines": [{"receipt_line": rl, "quantity": "5"}]},
        format="json",
    ).data
    r = client.post(f"{BASE}/bills/{bill['id']}/post/")
    assert r.status_code == 409 and r.data["error"]["code"] == "bill_exceeds_receipt"
    assert SupplierBill.objects.get(pk=bill["id"]).status == "draft"
    # Stocked items can't be billed straight from the PO line (three-way match).
    r = client.post(
        f"{BASE}/bills/",
        {
            "supplier": setup["supplier"]["id"],
            "lines": [{"order_line": po["lines"][0]["id"], "quantity": "1"}],
        },
        format="json",
    )
    assert r.status_code == 400


def test_duplicate_posting_and_supplier_reference(client, setup):
    po = _po(client, setup, with_expense=False)
    rl = _receive(client, po, "10").data["lines"][0]["id"]

    def bill(qty, ref):
        return client.post(
            f"{BASE}/bills/",
            {
                "supplier": setup["supplier"]["id"],
                "supplier_reference": ref,
                "lines": [{"receipt_line": rl, "quantity": qty}],
            },
            format="json",
        ).data

    b = bill("5", "INV-77")
    assert client.post(f"{BASE}/bills/{b['id']}/post/").status_code == 200
    again = client.post(f"{BASE}/bills/{b['id']}/post/")
    assert again.status_code == 409 and again.data["error"]["code"] == "already_posted"
    assert JournalEntry.objects.filter(source_type="supplier_bill").count() == 1
    dup = bill("5", "INV-77")
    r = client.post(f"{BASE}/bills/{dup['id']}/post/")
    assert r.status_code == 409 and r.data["error"]["code"] == "duplicate_supplier_reference"
    assert (
        client.put(
            f"{BASE}/bills/{b['id']}/",
            {"supplier": setup["supplier"]["id"], "lines": [{"receipt_line": rl, "quantity": "1"}]},
            format="json",
        ).status_code
        == 409
    )
    assert client.delete(f"{BASE}/bills/{dup['id']}/").status_code == 204


def test_idempotent_receive_replays_instead_of_receiving_twice(org, client, setup):
    po = _po(client, setup, with_expense=False)
    first = _receive(client, po, "4", key="grn-abc")
    second = _receive(client, po, "4", key="grn-abc")
    assert first.status_code == second.status_code == 201
    assert second["Idempotent-Replayed"] == "true"
    assert second.data["id"] == str(first.data["id"])
    assert GoodsReceipt.objects.filter(organization=org).count() == 1
    assert StockLevel.objects.get(product=setup["product"]).quantity_on_hand == 4
    reused = _receive(client, po, "5", key="grn-abc")
    assert reused.status_code == 422 and reused.data["error"]["code"] == "idempotency_key_reused"
    # A failed request frees its key so the client can fix and retry.
    failed = _receive(client, po, "50", key="grn-new")
    assert failed.status_code == 409
    assert _receive(client, po, "6", key="grn-new").status_code == 201


def test_idempotent_payment_records_once(org, client, setup):
    po = _po(client, setup, with_expense=False)
    rl = _receive(client, po, "10").data["lines"][0]["id"]
    b = client.post(
        f"{BASE}/bills/",
        {"supplier": setup["supplier"]["id"], "lines": [{"receipt_line": rl, "quantity": "10"}]},
        format="json",
    ).data
    client.post(f"{BASE}/bills/{b['id']}/post/")
    body = {
        "supplier": setup["supplier"]["id"],
        "payment_method": str(payment_method(org).pk),
        "amount": "100",
        "allocations": [{"bill": b["id"], "amount": "100"}],
    }
    r1 = client.post(f"{BASE}/payments/", body, format="json", HTTP_IDEMPOTENCY_KEY="pay-1")
    r2 = client.post(f"{BASE}/payments/", body, format="json", HTTP_IDEMPOTENCY_KEY="pay-1")
    assert r1.status_code == r2.status_code == 201 and r1.data["id"] == r2.data["id"]
    assert SupplierPayment.objects.filter(organization=org).count() == 1
    bad = {**body, "amount": "90"}
    r = client.post(f"{BASE}/payments/", bad, format="json")
    assert r.status_code == 400 and "allocations" in r.data["error"]["field_errors"]


@pytest.mark.django_db(transaction=True)
def test_concurrent_receipts_cannot_overreceive(make_member):
    org = OrganizationFactory()
    user = make_member(org, owner=True)
    supplier = services.save_supplier(organization=org, actor=user, data={"name": "S"})
    product = make_product(org)
    po = services.save_purchase_order(
        organization=org,
        actor=user,
        data={
            "supplier": supplier,
            "lines": [{"product": product, "quantity": 5, "unit_cost": 10}],
        },
    )
    services.confirm_purchase_order(organization=org, actor=user, order_id=po.pk)
    line = po.lines.get()

    def receive(_):
        r = services.create_receipt(
            organization=org,
            actor=user,
            order_id=po.pk,
            data={"lines": [{"order_line": line, "quantity": 5}]},
        )
        return services.post_receipt(organization=org, actor=user, receipt_id=r.pk)

    results = race(4, receive)
    ok = [r for r in results if isinstance(r, GoodsReceipt)]
    errors = [r for r in results if isinstance(r, Exception)]
    assert len(ok) == 1 and len(errors) == 3, results
    assert all(getattr(e, "code", "") == "receipt_exceeds_order" for e in errors)
    assert StockLevel.objects.get(product=product).quantity_on_hand == 5
    assert StockMovement.objects.filter(product=product).count() == 1
    assert balance(org, "grni") == D("50.00")


def test_permissions_by_role(org, make_member, auth_client, setup, client):
    po = _po(client, setup, with_expense=False)
    rep = auth_client(make_member(org, roles=["Sales Rep"]), org)
    assert rep.get(f"{BASE}/orders/").status_code == 403
    buyer = auth_client(make_member(org, roles=["Purchasing Officer"]), org)
    assert buyer.get(f"{BASE}/orders/").status_code == 200
    assert _receive(buyer, po, "2").status_code == 201
    rl = client.get(f"{BASE}/receipts/?purchase_order={po['id']}").data["results"][0]["lines"][0]
    bill = buyer.post(
        f"{BASE}/bills/",
        {
            "supplier": setup["supplier"]["id"],
            "lines": [{"receipt_line": rl["id"], "quantity": "2"}],
        },
        format="json",
    )
    assert bill.status_code == 201
    accountant = auth_client(make_member(org, roles=["Accountant"]), org)
    assert _receive(accountant, po, "1").status_code == 403
    assert accountant.post(f"{BASE}/bills/{bill.data['id']}/post/").status_code == 200
    stock = auth_client(make_member(org, roles=["Inventory Manager"]), org)
    assert _receive(stock, po, "1").status_code == 201
    assert stock.post(f"{BASE}/bills/{bill.data['id']}/post/").status_code == 403
    assert stock.post(f"{BASE}/payments/", {}, format="json").status_code == 403
    assert accountant.get(f"{BASE}/reports/payables-reconciliation/").status_code == 200
    assert buyer.get(f"{BASE}/reports/payables-reconciliation/").status_code == 403


def test_cancel_rules(client, setup):
    po = _po(client, setup, with_expense=False)
    _receive(client, po, "1")
    r = client.post(f"{BASE}/orders/{po['id']}/cancel/")
    assert r.status_code == 409 and r.data["error"]["code"] == "order_in_progress"
    po2 = _po(client, setup, with_expense=False)
    assert client.post(f"{BASE}/orders/{po2['id']}/cancel/").data["status"] == "cancelled"
    assert client.post(f"{BASE}/orders/{po2['id']}/cancel/").status_code == 409
