"""Decision D11 (approved 2026-12-04): purchase price variance on supplier bills.

Baseline is the goods receipt cost. The variance of each stock line is split by the share
of the billed quantity still on hand: that part revalues inventory (weighted average), the
sold/consumed part goes to Purchase Price Variance (5100). Up to and including the
tolerance (default 5%) posts automatically; above it needs an authorized approval.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest

from apps.audit.models import AuditLog
from apps.finance.models import JournalEntry
from apps.inventory.models import StockLevel, StockMovement
from apps.inventory.selectors import inventory_reconciliation
from apps.procurement import services
from apps.procurement.models import SupplierBill, SupplierBillLine
from tests.factories import OrganizationFactory
from tests.flows import balance, ledger_lines, race, tax_rate, trial_balance_ok
from tests.isolation import make_product

D = Decimal
pytestmark = pytest.mark.django_db
BASE = "/api/v1/procurement"

INVENTORY, INPUT_TAX, AP, GRNI, PPV = "1300", "1400", "2000", "2050", "5100"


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
def owner2(org, make_member):
    """A second Owner: allowed to decide variances on bills the first Owner raised."""
    return make_member(org, owner=True)


@pytest.fixture
def approver(org, owner2, auth_client):
    return auth_client(owner2, org)


@pytest.fixture
def setup(org, client):
    supplier = client.post(
        f"{BASE}/suppliers/", {"name": "Faisalabad Mills", "payment_terms_days": 30}, format="json"
    ).data
    product = make_product(org, sku="FABRIC", name="Fabric roll")
    tax = tax_rate(org, "18")
    return {"supplier": supplier, "product": product, "tax": tax}


def _po(client, setup, qty="100", cost="500"):
    r = client.post(
        f"{BASE}/orders/",
        {
            "supplier": setup["supplier"]["id"],
            "lines": [
                {
                    "product": str(setup["product"].pk),
                    "quantity": qty,
                    "unit_cost": cost,
                    "tax_rate": str(setup["tax"].pk),
                }
            ],
        },
        format="json",
    )
    assert r.status_code == 201, r.data
    r = client.post(f"{BASE}/orders/{r.data['id']}/confirm/")
    assert r.status_code == 200, r.data
    return r.data


def _receive(client, po, qty):
    r = client.post(
        f"{BASE}/orders/{po['id']}/receive/",
        {"lines": [{"order_line": po["lines"][0]["id"], "quantity": qty}]},
        format="json",
    )
    assert r.status_code == 201, r.data
    return r.data["lines"][0]["id"]


def _bill(client, setup, lines, bill_id=None, ref=""):
    body = {
        "supplier": setup["supplier"]["id"],
        "supplier_reference": ref,
        "lines": [{"receipt_line": rl, "quantity": q, "unit_cost": c} for rl, q, c in lines],
    }
    if bill_id:
        r = client.put(f"{BASE}/bills/{bill_id}/", body, format="json")
        assert r.status_code == 200, r.data
    else:
        r = client.post(f"{BASE}/bills/", body, format="json")
        assert r.status_code == 201, r.data
    return r.data


def _post(client, bill, key=None):
    headers = {"HTTP_IDEMPOTENCY_KEY": key} if key else {}
    return client.post(f"{BASE}/bills/{bill['id']}/post/", **headers)


def _consume(org, owner, setup, qty):
    """Stock leaves the warehouse (sold or consumed) at the current weighted average."""
    from apps.inventory.models import Warehouse
    from apps.inventory.services import adjust_stock

    adjust_stock(
        organization=org,
        actor=owner,
        product_id=setup["product"].pk,
        warehouse_id=Warehouse.objects.get(organization=org, is_default=True).pk,
        quantity_change=D(f"-{qty}"),
        reason="Consumed in production",
    )


def _sell(org, owner, setup, qty):
    """Deliver to a customer through the sales flow (COGS at the average cost)."""
    from apps.crm.models import Customer
    from apps.sales import services as sales

    customer = Customer.objects.create(organization=org, code=f"C{qty}", name="Buyer")
    so = sales.save_sales_order(
        organization=org,
        actor=owner,
        data={
            "customer": customer,
            "lines": [{"product": setup["product"], "quantity": qty, "unit_price": 900}],
        },
    )
    sales.confirm_sales_order(organization=org, actor=owner, order_id=so.pk)
    d = sales.create_delivery(
        organization=org,
        actor=owner,
        order_id=so.pk,
        data={"lines": [{"order_line": so.lines.get(), "quantity": qty}]},
    )
    sales.post_delivery(organization=org, actor=owner, delivery_id=d.pk)


def _level(setup):
    return StockLevel.objects.get(product=setup["product"])


def _books_ok(org):
    assert trial_balance_ok(org)
    assert inventory_reconciliation(org)["reconciled"]


# ------------------------------------------------------------------ tolerance bands
def test_exact_match_posts_without_variance(org, client, setup):
    rl = _receive(client, _po(client, setup), "100")
    bill = _bill(client, setup, [(rl, "100", "500")])
    assert bill["variance_status"] == "none" and bill["price_variance_total"] == "0.00"
    r = _post(client, bill)
    assert r.status_code == 200, r.data
    assert ledger_lines(r.data["journal_entry"]["id"]) == {
        GRNI: (D("50000.00"), D(0)),
        INPUT_TAX: (D("9000.00"), D(0)),
        AP: (D(0), D("59000.00")),
    }
    assert balance(org, "grni") == 0 and balance(org, "price_variance") == 0
    assert not StockMovement.objects.filter(movement_type="revaluation").exists()
    assert _level(setup).average_cost == 500
    _books_ok(org)


def test_variance_below_tolerance_all_on_hand_revalues_inventory(org, client, setup):
    rl = _receive(client, _po(client, setup), "100")
    bill = _bill(client, setup, [(rl, "100", "520")])  # +4%
    line = bill["lines"][0]
    assert bill["variance_status"] == "within_tolerance"
    assert (line["variance_amount"], line["variance_percent"]) == ("2000.00", "4.0000")
    assert line["over_tolerance"] is False
    r = _post(client, bill)
    assert r.status_code == 200, r.data
    assert ledger_lines(r.data["journal_entry"]["id"]) == {
        GRNI: (D("50000.00"), D(0)),
        INVENTORY: (D("2000.00"), D(0)),
        INPUT_TAX: (D("9360.00"), D(0)),
        AP: (D(0), D("61360.00")),
    }
    line = r.data["lines"][0]
    assert (line["variance_to_inventory"], line["variance_to_ppv"]) == ("2000.00", "0.00")
    level = _level(setup)
    assert (level.quantity_on_hand, level.stock_value, level.average_cost) == (100, 52000, 520)
    mv = StockMovement.objects.get(movement_type="revaluation")
    assert mv.quantity == 0 and mv.total_cost == D("2000.00")
    assert (
        mv.source_type == "supplier_bill"
        and str(mv.journal_entry_id) == (r.data["journal_entry"]["id"])
    )
    assert balance(org, "grni") == 0 and balance(org, "price_variance") == 0
    _books_ok(org)


def test_variance_exactly_at_tolerance_posts_automatically(org, client, setup):
    rl = _receive(client, _po(client, setup), "100")
    bill = _bill(client, setup, [(rl, "100", "525")])  # exactly +5%
    assert bill["variance_status"] == "within_tolerance"
    assert bill["lines"][0]["variance_percent"] == "5.0000"
    assert _post(client, bill).status_code == 200
    assert _level(setup).average_cost == 525
    _books_ok(org)


def test_negative_variance_exactly_at_tolerance(org, client, setup):
    rl = _receive(client, _po(client, setup), "100")
    bill = _bill(client, setup, [(rl, "100", "475")])  # exactly -5%
    assert bill["variance_status"] == "within_tolerance"
    r = _post(client, bill)
    assert r.status_code == 200
    assert ledger_lines(r.data["journal_entry"]["id"])[INVENTORY] == (D(0), D("2500.00"))
    assert _level(setup).average_cost == 475
    _books_ok(org)


def test_variance_above_tolerance_needs_approval_then_posts(org, client, approver, owner2, setup):
    rl = _receive(client, _po(client, setup), "100")
    bill = _bill(client, setup, [(rl, "100", "530")])  # +6%
    assert bill["variance_status"] == "pending_approval"
    assert bill["variance_tolerance_percent"] == "5.0000"
    assert bill["lines"][0]["over_tolerance"] is True
    r = _post(client, bill)
    assert r.status_code == 409
    err = r.data["error"]
    assert err["code"] == "price_variance_requires_approval"
    assert err["details"]["price_variance"] == "3000.00"
    assert err["details"]["lines"][0]["variance_percent"] == "6.0000"
    assert SupplierBill.objects.get(pk=bill["id"]).status == "draft"
    assert not JournalEntry.objects.filter(source_type="supplier_bill").exists()
    assert not StockMovement.objects.filter(movement_type="revaluation").exists()

    r = approver.post(f"{BASE}/bills/{bill['id']}/approve-variance/", {"comment": "Fuel surcharge"})
    assert r.status_code == 200, r.data
    assert r.data["variance_status"] == "approved"
    assert r.data["variance_decided_by"]["id"] == str(owner2.pk)
    assert r.data["variance_comment"] == "Fuel surcharge" and r.data["variance_decided_at"]
    r = _post(client, bill)
    assert r.status_code == 200, r.data
    assert r.data["variance_status"] == "approved"
    assert ledger_lines(r.data["journal_entry"]["id"])[INVENTORY] == (D("3000.00"), D(0))
    assert _level(setup).average_cost == 530
    _books_ok(org)


def test_tolerance_is_configurable_per_organization(org, client, setup):
    org.price_variance_tolerance_percent = D("10")
    org.save()
    rl = _receive(client, _po(client, setup), "100")
    assert _bill(client, setup, [(rl, "50", "540")])["variance_status"] == "within_tolerance"
    org.price_variance_tolerance_percent = D("0")
    org.save()
    assert _bill(client, setup, [(rl, "50", "501")])["variance_status"] == "pending_approval"
    # The setting is exposed (and validated) on the organization API.
    r = client.patch(
        "/api/v1/organization/", {"price_variance_tolerance_percent": "150"}, format="json"
    )
    assert r.status_code == 400


def test_receipt_at_zero_cost_always_needs_approval(org, client, setup):
    rl = _receive(client, _po(client, setup, cost="0"), "10")
    bill = _bill(client, setup, [(rl, "10", "5")])
    assert bill["variance_status"] == "pending_approval"
    assert bill["lines"][0]["variance_percent"] is None


# ------------------------------------------------------------------ allocation
def test_stock_entirely_sold_goes_to_ppv(org, client, owner, setup):
    rl = _receive(client, _po(client, setup), "100")
    _sell(org, owner, setup, 100)
    r = _post(client, _bill(client, setup, [(rl, "100", "520")]))
    assert r.status_code == 200, r.data
    assert ledger_lines(r.data["journal_entry"]["id"]) == {
        GRNI: (D("50000.00"), D(0)),
        PPV: (D("2000.00"), D(0)),
        INPUT_TAX: (D("9360.00"), D(0)),
        AP: (D(0), D("61360.00")),
    }
    assert balance(org, "price_variance") == D("2000.00")
    assert not StockMovement.objects.filter(movement_type="revaluation").exists()
    assert _level(setup).stock_value == 0
    _books_ok(org)


def test_stock_entirely_consumed_goes_to_ppv(org, client, owner, setup):
    rl = _receive(client, _po(client, setup), "100")
    _consume(org, owner, setup, 100)
    r = _post(client, _bill(client, setup, [(rl, "100", "490")]))  # -2%
    assert r.status_code == 200, r.data
    assert ledger_lines(r.data["journal_entry"]["id"])[PPV] == (D(0), D("1000.00"))
    assert balance(org, "price_variance") == D("-1000.00")
    _books_ok(org)


def test_partially_remaining_stock_splits_variance(org, client, owner, setup):
    """The documented worked example (DATABASE_SCHEMA §8.5)."""
    rl = _receive(client, _po(client, setup), "100")
    _sell(org, owner, setup, 40)
    cogs_before = balance(org, "cogs")
    r = _post(client, _bill(client, setup, [(rl, "100", "520")]))
    assert r.status_code == 200, r.data
    assert ledger_lines(r.data["journal_entry"]["id"]) == {
        GRNI: (D("50000.00"), D(0)),
        INVENTORY: (D("1200.00"), D(0)),
        PPV: (D("800.00"), D(0)),
        INPUT_TAX: (D("9360.00"), D(0)),
        AP: (D(0), D("61360.00")),
    }
    line = SupplierBillLine.objects.get(bill_id=r.data["id"])
    assert (line.variance_amount, line.variance_to_inventory, line.variance_to_ppv) == (
        D("2000.00"),
        D("1200.00"),
        D("800.00"),
    )
    level = _level(setup)
    assert (level.quantity_on_hand, level.stock_value, level.average_cost) == (60, 31200, 520)
    # PPV is reported with cost of goods sold; COGS posted at delivery is not restated.
    assert balance(org, "cogs") == cogs_before
    assert balance(org, "price_variance") == D("800.00")
    _books_ok(org)


def test_partial_receipts_and_partial_bills(org, client, owner, setup):
    po = _po(client, setup, qty="100", cost="500")
    rl1 = _receive(client, po, "60")
    rl2 = _receive(client, po, "40")
    # Bill 1: 30 of the first receipt at +2%, all on hand.
    b1 = _post(client, _bill(client, setup, [(rl1, "30", "510")], ref="INV-1"))
    assert b1.status_code == 200, b1.data
    assert ledger_lines(b1.data["journal_entry"]["id"])[INVENTORY] == (D("300.00"), D(0))
    # Sell 85 of the 100 on hand: 15 left.
    _sell(org, owner, setup, 85)
    # Bill 2: the other 30 of receipt 1 and all of receipt 2 at +2%.
    b2 = _post(client, _bill(client, setup, [(rl1, "30", "510"), (rl2, "40", "510")], ref="INV-2"))
    assert b2.status_code == 200, b2.data
    lines = {ln.line_no: ln for ln in SupplierBillLine.objects.filter(bill_id=b2.data["id"])}
    # Line 1: 300 variance; 15 of 30 on hand -> 150 to inventory, 150 to PPV.
    assert (lines[1].variance_to_inventory, lines[1].variance_to_ppv) == (D("150.00"), D("150.00"))
    # Line 2: 400 variance; 15 of 40 on hand -> 150 to inventory, 250 to PPV.
    assert (lines[2].variance_to_inventory, lines[2].variance_to_ppv) == (D("150.00"), D("250.00"))
    assert ledger_lines(b2.data["journal_entry"]["id"]) == {
        GRNI: (D("35000.00"), D(0)),
        INVENTORY: (D("300.00"), D(0)),
        PPV: (D("400.00"), D(0)),
        INPUT_TAX: (D("6426.00"), D(0)),
        AP: (D(0), D("42126.00")),
    }
    assert balance(org, "grni") == 0
    from apps.procurement.models import GoodsReceiptLine

    assert all(
        g.quantity_billed == g.quantity and g.value_billed == g.value
        for g in GoodsReceiptLine.objects.filter(pk__in=[rl1, rl2])
    )
    # Over-billing a receipt is still refused.
    r = client.post(
        f"{BASE}/bills/",
        {"supplier": setup["supplier"]["id"], "lines": [{"receipt_line": rl2, "quantity": "1"}]},
        format="json",
    )
    assert _post(client, r.data).data["error"]["code"] == "bill_exceeds_receipt"
    _books_ok(org)


def test_rounding_goes_to_ppv_and_entry_balances(org, client, owner, setup):
    rl = _receive(client, _po(client, setup, qty="3", cost="10"), "3")
    _sell(org, owner, setup, 1)  # 2 of 3 on hand -> share 2/3
    r = _post(client, _bill(client, setup, [(rl, "3", "10.10")]))  # +1%, variance 0.30
    assert r.status_code == 200, r.data
    line = SupplierBillLine.objects.get(bill_id=r.data["id"])
    assert line.variance_to_inventory == D("0.20") and line.variance_to_ppv == D("0.10")
    assert line.variance_to_inventory + line.variance_to_ppv == line.variance_amount
    _books_ok(org)


def test_reduction_never_takes_stock_value_below_zero(org, client, owner, setup):
    org.price_variance_tolerance_percent = D("100")
    org.save()
    rl = _receive(client, _po(client, setup, qty="10", cost="100"), "10")
    _sell(org, owner, setup, 5)
    r = _post(client, _bill(client, setup, [(rl, "10", "0")]))  # billed free: -1,000
    assert r.status_code == 200, r.data
    line = SupplierBillLine.objects.get(bill_id=r.data["id"])
    assert line.variance_to_inventory == D("-500.00") and line.variance_to_ppv == D("-500.00")
    level = _level(setup)
    assert level.stock_value == 0 and level.average_cost == 0
    _books_ok(org)


# ------------------------------------------------------------------ approval workflow
def test_rejection_requires_comment_and_blocks_posting(org, client, approver, setup):
    rl = _receive(client, _po(client, setup), "100")
    bill = _bill(client, setup, [(rl, "100", "600")])  # +20%
    r = approver.post(f"{BASE}/bills/{bill['id']}/reject-variance/", {"comment": ""})
    assert r.status_code == 400
    r = approver.post(
        f"{BASE}/bills/{bill['id']}/reject-variance/", {"comment": "Price not agreed"}
    )
    assert r.status_code == 200 and r.data["variance_status"] == "rejected"
    r = _post(client, bill)
    assert r.status_code == 409 and r.data["error"]["code"] == "price_variance_rejected"
    # A decided variance can't be decided again.
    r = approver.post(f"{BASE}/bills/{bill['id']}/approve-variance/", {})
    assert r.status_code == 409 and r.data["error"]["code"] == "price_variance_not_pending"
    # Correcting the bill re-assesses it; at the agreed price it posts without approval.
    bill = _bill(client, setup, [(rl, "100", "500")], bill_id=bill["id"])
    assert bill["variance_status"] == "none" and bill["variance_comment"] == ""
    assert _post(client, bill).status_code == 200
    _books_ok(org)


def test_editing_after_approval_needs_new_approval(org, client, approver, setup):
    rl = _receive(client, _po(client, setup), "100")
    bill = _bill(client, setup, [(rl, "100", "530")])
    assert approver.post(f"{BASE}/bills/{bill['id']}/approve-variance/", {}).status_code == 200
    bill = _bill(client, setup, [(rl, "100", "560")], bill_id=bill["id"])
    assert bill["variance_status"] == "pending_approval" and bill["variance_decided_by"] is None
    r = _post(client, bill)
    assert r.data["error"]["code"] == "price_variance_requires_approval"


def test_within_tolerance_cannot_be_approved(org, client, approver, setup):
    rl = _receive(client, _po(client, setup), "100")
    bill = _bill(client, setup, [(rl, "100", "510")])
    r = approver.post(f"{BASE}/bills/{bill['id']}/approve-variance/", {})
    assert r.status_code == 409 and r.data["error"]["code"] == "price_variance_not_pending"


def test_only_authorized_managers_can_decide(org, client, setup, make_member, auth_client):
    rl = _receive(client, _po(client, setup), "100")
    bill = _bill(client, setup, [(rl, "100", "530")])
    officer = auth_client(make_member(org, roles=["Purchasing Officer"]), org)
    viewer = auth_client(make_member(org, roles=["Viewer"]), org)
    accountant = auth_client(make_member(org, roles=["Accountant"]), org)
    for c in (officer, viewer):
        for act in ("approve-variance", "reject-variance"):
            r = c.post(f"{BASE}/bills/{bill['id']}/{act}/", {"comment": "x"})
            assert r.status_code == 403, (act, r.data)
    # The officer can see the bill and try to post, but posting is still blocked.
    assert officer.get(f"{BASE}/bills/{bill['id']}/").status_code == 200
    r = officer.post(f"{BASE}/bills/{bill['id']}/post/")
    assert r.status_code == 409 and r.data["error"]["code"] == "price_variance_requires_approval"
    assert SupplierBill.objects.get(pk=bill["id"]).variance_status == "pending_approval"
    # Another organization's user can't reach the bill at all.
    other = OrganizationFactory()
    stranger = auth_client(make_member(other, owner=True), other)
    assert stranger.post(f"{BASE}/bills/{bill['id']}/approve-variance/", {}).status_code == 404
    # The accountant role carries procurement.approve_price_variance.
    r = accountant.post(f"{BASE}/bills/{bill['id']}/approve-variance/", {"comment": "OK"})
    assert r.status_code == 200 and r.data["variance_status"] == "approved"
    assert officer.post(f"{BASE}/bills/{bill['id']}/post/").status_code == 200


def test_audit_history_records_calculation_and_decision(org, client, approver, owner2, setup):
    rl = _receive(client, _po(client, setup), "100")
    bill = _bill(client, setup, [(rl, "100", "530")])
    approver.post(f"{BASE}/bills/{bill['id']}/approve-variance/", {"comment": "Agreed"})
    _post(client, bill)
    logs = {
        a.action: a
        for a in AuditLog.objects.filter(organization=org, entity_id=bill["id"]).order_by(
            "created_at"
        )
    }
    saved = logs["procurement.bill_saved"].changes
    assert saved["variance_status"] == "pending_approval" and saved["price_variance"] == "3000.00"
    approved = logs["procurement.price_variance_approved"]
    assert approved.actor_user_id == owner2.pk and approved.changes["comment"] == "Agreed"
    assert approved.changes["lines"][0]["variance_percent"] == "6.0000"
    posted = logs["procurement.bill_posted"].changes
    assert posted["variance_split"][0]["to_inventory"] == "3000.00"


# ------------------------------------------------------------------ separation of duties
def _decide(c, bill, act, comment="Checked"):
    return c.post(f"{BASE}/bills/{bill['id']}/{act}-variance/", {"comment": comment})


def test_owner_cannot_decide_own_bill(org, client, owner, setup):
    rl = _receive(client, _po(client, setup), "100")
    bill = _bill(client, setup, [(rl, "100", "530")])
    assert bill["created_by"]["id"] == bill["updated_by"]["id"] == str(owner.pk)
    for act in ("approve", "reject"):
        r = _decide(client, bill, act)
        assert r.status_code == 403, r.data
        assert r.data["error"]["code"] == "price_variance_self_approval"
    stored = SupplierBill.objects.get(pk=bill["id"])
    assert stored.variance_status == "pending_approval" and stored.variance_decided_by is None
    assert _post(client, bill).data["error"]["code"] == "price_variance_requires_approval"
    assert not AuditLog.objects.filter(
        organization=org, action__startswith="procurement.price_variance_"
    ).exists()


def test_last_editor_cannot_decide_even_if_someone_else_created_it(
    org, client, approver, owner2, setup
):
    rl = _receive(client, _po(client, setup), "100")
    bill = _bill(client, setup, [(rl, "100", "530")])  # created by the first Owner
    bill = _bill(approver, setup, [(rl, "100", "540")], bill_id=bill["id"])  # edited by owner2
    assert bill["updated_by"]["id"] == str(owner2.pk)
    assert _decide(approver, bill, "approve").data["error"]["code"] == (
        "price_variance_self_approval"
    )
    # ... and neither can the creator.
    assert _decide(client, bill, "approve").status_code == 403


def test_another_owner_approves_and_the_creator_posts(org, client, approver, owner2, setup):
    rl = _receive(client, _po(client, setup), "100")
    bill = _bill(client, setup, [(rl, "100", "530")])
    r = _decide(approver, bill, "approve")
    assert r.status_code == 200 and r.data["variance_decided_by"]["id"] == str(owner2.pk)
    # Deciding is not editing: the creator stays the last editor.
    assert r.data["updated_by"]["id"] == bill["created_by"]["id"]
    assert _post(client, bill).status_code == 200
    _books_ok(org)


def test_accountant_approves_bill_raised_by_purchasing_officer(
    org, setup, make_member, auth_client
):
    officer = auth_client(make_member(org, roles=["Purchasing Officer"]), org)
    accountant_user = make_member(org, roles=["Accountant"])
    accountant = auth_client(accountant_user, org)
    rl = _receive(officer, _po(officer, setup), "100")
    bill = _bill(officer, setup, [(rl, "100", "530")])
    assert _decide(officer, bill, "approve").status_code == 403  # lacks the permission
    r = _decide(accountant, bill, "approve")
    assert r.status_code == 200 and r.data["variance_decided_by"]["id"] == str(accountant_user.pk)
    assert officer.post(f"{BASE}/bills/{bill['id']}/post/").status_code == 200


def test_accountant_cannot_decide_a_bill_they_edited(org, client, setup, make_member, auth_client):
    accountant = auth_client(make_member(org, roles=["Accountant"]), org)
    rl = _receive(client, _po(client, setup), "100")
    bill = _bill(client, setup, [(rl, "100", "530")])
    bill = _bill(accountant, setup, [(rl, "100", "530")], bill_id=bill["id"])
    r = _decide(accountant, bill, "approve")
    assert r.status_code == 403 and r.data["error"]["code"] == "price_variance_self_approval"


def test_owner_of_another_organization_cannot_decide(org, client, setup, make_member, auth_client):
    rl = _receive(client, _po(client, setup), "100")
    bill = _bill(client, setup, [(rl, "100", "530")])
    other = OrganizationFactory()
    stranger = auth_client(make_member(other, owner=True), other)
    for act in ("approve", "reject"):
        assert _decide(stranger, bill, act).status_code == 404
    # Pointing the other organization's header at this org doesn't work either.
    outsider = auth_client(make_member(other, owner=True), org)
    assert _decide(outsider, bill, "approve").status_code in (403, 404)
    assert SupplierBill.objects.get(pk=bill["id"]).variance_status == "pending_approval"


def test_service_refuses_self_approval_without_the_api(org, owner, owner2, setup, client):
    from apps.core.exceptions import PermissionDenied

    rl = _receive(client, _po(client, setup), "100")
    bill = _bill(client, setup, [(rl, "100", "530")])
    with pytest.raises(PermissionDenied) as exc:
        services.decide_price_variance(
            organization=org, actor=owner, bill_id=bill["id"], approve=True
        )
    assert exc.value.code == "price_variance_self_approval"
    decided = services.decide_price_variance(
        organization=org, actor=owner2, bill_id=bill["id"], approve=True
    )
    assert decided.variance_status == "approved"


# ------------------------------------------------------------------ duplicates and concurrency
def test_duplicate_posting_prevented_and_idempotent_replay(org, client, setup):
    rl = _receive(client, _po(client, setup), "100")
    bill = _bill(client, setup, [(rl, "100", "520")])
    r1 = _post(client, bill, key="bill-post-1")
    r2 = _post(client, bill, key="bill-post-1")
    assert r1.status_code == r2.status_code == 200 and r1.json() == r2.json()
    r3 = _post(client, bill)
    assert r3.status_code == 409
    assert JournalEntry.objects.filter(source_type="supplier_bill").count() == 1
    assert StockMovement.objects.filter(movement_type="revaluation").count() == 1
    assert _level(setup).stock_value == D("52000.00")
    # A second bill for the same receipt can't clear it again.
    again = client.post(
        f"{BASE}/bills/",
        {"supplier": setup["supplier"]["id"], "lines": [{"receipt_line": rl, "quantity": "1"}]},
        format="json",
    ).data
    assert _post(client, again).data["error"]["code"] == "bill_exceeds_receipt"
    _books_ok(org)


def test_revaluation_movement_is_unique_per_bill_line(org, client, owner, setup):
    from django.db import transaction

    from apps.inventory.models import Warehouse
    from apps.inventory.services import DuplicateMovement, absorb_cost_variance

    rl = _receive(client, _po(client, setup), "100")
    bill = _post(client, _bill(client, setup, [(rl, "100", "520")])).data
    line_id = bill["lines"][0]["id"]
    with pytest.raises(DuplicateMovement), transaction.atomic():
        absorb_cost_variance(
            organization=org,
            actor=owner,
            product=setup["product"],
            warehouse=Warehouse.objects.get(organization=org, is_default=True),
            quantity=D(100),
            variance=D(1),
            movement_date=dt.date.today(),
            memo="replay",
            source_type="supplier_bill",
            source_id=bill["id"],
            source_line_id=line_id,
        )


@pytest.mark.django_db(transaction=True)
def test_concurrent_posting_of_a_variance_bill_posts_once(make_member):
    from apps.inventory.models import Warehouse
    from apps.procurement.models import Supplier

    org = OrganizationFactory()
    user = make_member(org, owner=True)
    supplier = Supplier.objects.create(organization=org, code="S1", name="S")
    product = make_product(org)
    po = services.save_purchase_order(
        organization=org,
        actor=user,
        data={
            "supplier": supplier,
            "lines": [{"product": product, "quantity": 10, "unit_cost": 100}],
        },
    )
    services.confirm_purchase_order(organization=org, actor=user, order_id=po.pk)
    receipt = services.create_receipt(
        organization=org,
        actor=user,
        order_id=po.pk,
        data={
            "warehouse": Warehouse.objects.get(organization=org, is_default=True),
            "lines": [{"order_line": po.lines.get(), "quantity": 10}],
        },
    )
    receipt = services.post_receipt(organization=org, actor=user, receipt_id=receipt.pk)
    bill = services.save_bill(
        organization=org,
        actor=user,
        data={
            "supplier": supplier,
            "lines": [{"receipt_line": receipt.lines.get(), "quantity": 10, "unit_cost": 104}],
        },
    )
    results = race(3, lambda _: services.post_bill(organization=org, actor=user, bill_id=bill.pk))
    assert len([r for r in results if isinstance(r, SupplierBill)]) == 1, results
    assert JournalEntry.objects.filter(source_type="supplier_bill").count() == 1
    assert StockMovement.objects.filter(movement_type="revaluation").count() == 1
    assert StockLevel.objects.get(product=product).average_cost == 104
    assert trial_balance_ok(org)
