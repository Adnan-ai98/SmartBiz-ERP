"""Stock ledger: weighted average cost, ledger postings, invariants and concurrency."""

from __future__ import annotations

import datetime as dt
import random
import threading
from decimal import Decimal

import pytest
from django.db import IntegrityError, connection, transaction
from django.db.models import Sum

from apps.automation.models import OutboxEvent
from apps.finance import selectors as ledger_selectors
from apps.finance import services as ledger
from apps.inventory import selectors, services
from apps.inventory.models import StockLevel, StockMovement, Warehouse
from tests.factories import OrganizationFactory
from tests.isolation import make_product

pytestmark = pytest.mark.django_db
TODAY = dt.date.today()
D = Decimal


@pytest.fixture
def org():
    return OrganizationFactory()


@pytest.fixture
def user(org, make_member):
    return make_member(org, owner=True)


@pytest.fixture
def wh(org):
    return Warehouse.objects.get(organization=org, is_default=True)


def receive(org, product, wh, qty, cost):
    with transaction.atomic():
        return services.receive_stock(
            organization=org,
            actor=None,
            product=product,
            warehouse=wh,
            quantity=D(qty),
            unit_cost=D(cost),
            movement_date=TODAY,
        )


def issue(org, product, wh, qty, **kw):
    with transaction.atomic():
        return services.issue_stock(
            organization=org,
            actor=None,
            product=product,
            warehouse=wh,
            quantity=D(qty),
            movement_date=TODAY,
            **kw,
        )


def level(product, wh):
    return StockLevel.objects.get(product=product, warehouse=wh)


def test_weighted_average_cost(org, wh):
    p = make_product(org)
    receive(org, p, wh, 10, "100")
    receive(org, p, wh, 10, "130")
    lv = level(p, wh)
    assert (
        lv.quantity_on_hand == 20 and lv.average_cost == D("115") and lv.stock_value == D("2300.00")
    )
    out = issue(org, p, wh, 5)
    assert out.unit_cost == D("115") and out.total_cost == D("-575.00")
    receive(org, p, wh, 5, "200")
    lv = level(p, wh)
    assert (
        lv.quantity_on_hand == 20
        and lv.stock_value == D("2725.00")
        and lv.average_cost == D("136.25")
    )


def test_issuing_everything_leaves_exactly_zero_value(org, wh):
    p = make_product(org)
    receive(org, p, wh, 3, "10")
    receive(org, p, wh, 3, "10.01")  # avg 10.005 -> rounding risk
    issue(org, p, wh, 1)
    issue(org, p, wh, 5)
    lv = level(p, wh)
    assert lv.quantity_on_hand == 0 and lv.stock_value == 0


def test_cannot_issue_more_than_on_hand(org, wh):
    p = make_product(org)
    receive(org, p, wh, 2, "5")
    with pytest.raises(services.InsufficientStock) as exc:
        issue(org, p, wh, 3)
    assert exc.value.details["available"] == "2.0000"
    assert level(p, wh).quantity_on_hand == 2


def test_negative_stock_allowed_only_when_org_enables_it(org, wh):
    org.allow_negative_stock = True
    org.save()
    p = make_product(org, standard_cost=D("4"))
    receive(org, p, wh, 1, "4")
    issue(org, p, wh, 3)
    assert level(p, wh).quantity_on_hand == -2


def test_services_and_consumables_do_not_move_stock(org, wh):
    p = make_product(org, product_type="service")
    with pytest.raises(services.BusinessRuleViolation):
        receive(org, p, wh, 1, "1")


def test_same_source_line_cannot_issue_twice(org, wh):
    p = make_product(org)
    receive(org, p, wh, 10, "1")
    line = "22222222-2222-7222-8222-222222222222"
    issue(org, p, wh, 1, source_type="delivery", source_line_id=line)
    with pytest.raises(services.DuplicateMovement):
        issue(org, p, wh, 1, source_type="delivery", source_line_id=line)
    assert level(p, wh).quantity_on_hand == 9


def test_movements_are_append_only_in_the_database(org, wh):
    mv = receive(org, make_product(org), wh, 1, "1")
    with pytest.raises(IntegrityError), transaction.atomic():
        StockMovement.objects.filter(pk=mv.pk).update(quantity=D("5"))
    with pytest.raises(IntegrityError), transaction.atomic():
        StockMovement.objects.filter(pk=mv.pk).delete()


def test_adjustment_posts_to_ledger_and_reconciles(org, wh, user):
    p = make_product(org)
    services.record_opening_stock(
        organization=org,
        actor=user,
        product_id=p.pk,
        warehouse_id=wh.pk,
        quantity="10",
        unit_cost="50",
    )
    mv = services.adjust_stock(
        organization=org,
        actor=user,
        product_id=p.pk,
        warehouse_id=wh.pk,
        quantity_change="-2",
        reason="Damaged",
    )
    assert mv.journal_entry is not None and mv.total_cost == D("-100.00")
    inv = ledger.posting_account(org, "inventory")
    adj = ledger.posting_account(org, "inventory_adjustment")
    assert ledger_selectors.account_balance(org, inv) == D("400.00")
    assert ledger_selectors.account_balance(org, adj) == D("100.00")
    rec = selectors.inventory_reconciliation(org)
    assert rec["reconciled"] and rec["ledger_balance"] == D("400.00")


def test_adjustment_requires_reason(org, wh, user):
    p = make_product(org)
    with pytest.raises(services.ValidationFailed):
        services.adjust_stock(
            organization=org,
            actor=user,
            product_id=p.pk,
            warehouse_id=wh.pk,
            quantity_change="1",
            reason=" ",
        )


def test_transfer_moves_value_without_ledger_entry(org, wh, user):
    p = make_product(org)
    other = services.save_warehouse(
        organization=org, actor=user, data={"code": "B", "name": "Branch"}
    )
    receive(org, p, wh, 10, "8")
    out, inn = services.transfer_stock(
        organization=org,
        actor=user,
        product_id=p.pk,
        from_warehouse_id=wh.pk,
        to_warehouse_id=other.pk,
        quantity="4",
    )
    assert out.transfer_group_id == inn.transfer_group_id
    assert out.total_cost == -inn.total_cost == D("-32.00")
    assert level(p, other).average_cost == D("8")
    assert out.journal_entry is None


def test_low_stock_event_when_crossing_reorder_level(org, wh):
    p = make_product(org, reorder_level=D("5"))
    receive(org, p, wh, 10, "1")
    issue(org, p, wh, 4)
    assert not OutboxEvent.objects.filter(
        organization=org, event_type="inventory.stock_low"
    ).exists()
    issue(org, p, wh, 1)  # 6 -> 5 crosses the level
    issue(org, p, wh, 1)  # already below: no second event
    assert (
        OutboxEvent.objects.filter(organization=org, event_type="inventory.stock_low").count() == 1
    )


def test_cannot_archive_warehouse_with_stock(org, wh, user):
    other = services.save_warehouse(
        organization=org, actor=user, data={"code": "B", "name": "Branch"}
    )
    receive(org, make_product(org), other, 1, "1")
    with pytest.raises(services.BusinessRuleViolation):
        services.save_warehouse(
            organization=org, actor=user, data={"is_active": False}, warehouse=other
        )


def test_random_operations_keep_every_invariant(org, wh, user):
    """INV-1/INV-11: levels equal the movement sums, and the Inventory account equals stock value."""
    rng = random.Random(42)  # noqa: S311 - deterministic test data, not security
    other = services.save_warehouse(
        organization=org, actor=user, data={"code": "B", "name": "Branch"}
    )
    whs = [wh, other]
    products = [make_product(org) for _ in range(3)]
    for p in products:
        services.record_opening_stock(
            organization=org,
            actor=user,
            product_id=p.pk,
            warehouse_id=wh.pk,
            quantity="20",
            unit_cost=str(rng.randint(5, 50)),
        )
    for _ in range(120):
        p, w = rng.choice(products), rng.choice(whs)
        op = rng.choice(["receive", "issue", "adjust", "transfer"])
        qty = D(rng.randint(1, 8))
        try:
            if op == "receive":
                receive(org, p, w, qty, D(rng.randint(100, 9999)) / 100)
            elif op == "issue":
                issue(org, p, w, qty)
            elif op == "adjust":
                services.adjust_stock(
                    organization=org,
                    actor=user,
                    product_id=p.pk,
                    warehouse_id=w.pk,
                    quantity_change=qty * rng.choice([1, -1]),
                    reason="count",
                )
            else:
                services.transfer_stock(
                    organization=org,
                    actor=user,
                    product_id=p.pk,
                    from_warehouse_id=w.pk,
                    to_warehouse_id=next(x for x in whs if x != w).pk,
                    quantity=qty,
                )
        except services.InsufficientStock:
            pass
    for lv in StockLevel.objects.filter(organization=org):
        agg = StockMovement.objects.filter(product=lv.product, warehouse=lv.warehouse).aggregate(
            q=Sum("quantity"), v=Sum("total_cost")
        )
        assert lv.quantity_on_hand == agg["q"] and lv.stock_value == agg["v"]
        assert lv.quantity_on_hand >= 0 and lv.stock_value >= 0
        if lv.quantity_on_hand == 0:
            assert lv.stock_value == 0
    # Direct receipts/issues have no journal (their documents arrive in Phase 4), so compare only
    # what has been posted: the posted movements must equal the Inventory account exactly.
    posted = StockMovement.objects.filter(organization=org, journal_entry__isnull=False).aggregate(
        v=Sum("total_cost")
    )["v"]
    assert ledger_selectors.account_balance(org, ledger.posting_account(org, "inventory")) == posted


@pytest.mark.django_db(transaction=True)
def test_concurrent_issues_of_the_last_units_only_one_wins():
    org = OrganizationFactory()
    wh = Warehouse.objects.get(organization=org, is_default=True)
    p = make_product(org)
    receive(org, p, wh, 1, "10")
    results: list[str] = []
    barrier = threading.Barrier(4)

    def worker() -> None:
        try:
            barrier.wait()
            issue(org, p, wh, 1)
            results.append("ok")
        except services.InsufficientStock:
            results.append("insufficient")
        finally:
            connection.close()

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == ["insufficient"] * 3 + ["ok"]
    assert level(p, wh).quantity_on_hand == 0
