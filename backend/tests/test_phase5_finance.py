"""Phase 5 finance: P&L, balance sheet (balances incl. unclosed profit), AR/AP
aging, the overdue-invoice reminder job and the sales summary."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest
from django.db import transaction

from apps.automation.models import OutboxEvent
from apps.crm.models import Customer
from apps.finance import selectors
from apps.finance import services as ledger
from apps.finance.models import Account
from apps.procurement.models import Supplier
from apps.sales import services as sales_services
from tests.factories import OrganizationFactory
from tests.flows import expense_bill, opening_stock, payment_method, service_invoice
from tests.isolation import make_product

D = Decimal
pytestmark = pytest.mark.django_db
FIN = "/api/v1/finance/reports"
TODAY = dt.date.today()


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
def customer(org):
    return Customer.objects.create(
        organization=org, code="C1", name="Crescent Traders", email="ar@crescent.example"
    )


def _rent(org, owner, amount, day):
    ledger.ensure_fiscal_year(org, day)
    with transaction.atomic():
        ledger.post_journal_entry(
            organization=org,
            actor=owner,
            journal_code="GEN",
            entry_date=day,
            lines=[
                ledger.debit(Account.objects.get(organization=org, code="6100"), amount),
                ledger.credit(ledger.posting_account(org, "bank"), amount),
            ],
            memo="Rent",
        )


def test_profit_and_loss_and_balance_sheet(client, org, owner, customer):
    chair = make_product(org, sku="CH", name="Chair")
    opening_stock(org, chair, "10", "50")  # Dr Inventory 500 / Cr Opening balance equity
    service_invoice(org, owner, customer, "1000")
    _rent(org, owner, D("300"), TODAY)
    r = client.get(f"{FIN}/profit-and-loss/?from={TODAY.replace(month=1, day=1)}&to={TODAY}")
    assert r.status_code == 200, r.data
    assert r.data["revenue"]["total"] == D("1000")
    assert r.data["operating_expenses"]["total"] == D("300")
    assert r.data["gross_profit"] == D("1000") and r.data["net_profit"] == D("700")

    bs = client.get(f"{FIN}/balance-sheet/?as_of={TODAY}").data
    assert bs["balanced"] is True and bs["difference"] == 0
    assert bs["total_assets"] == D("1200")  # AR 1000 + inventory 500 - bank 300
    earnings = {r["name"]: r["amount"] for r in bs["equity"]["rows"] if not r["account_id"]}
    assert earnings == {"Profit for the current year": D("700")}


def test_balance_sheet_splits_prior_year_profit(client, org, owner, customer):
    last_year = TODAY.replace(year=TODAY.year - 1, month=6, day=15)
    service_invoice(org, owner, customer, "400", invoice_date=last_year)
    service_invoice(org, owner, customer, "250")
    bs = client.get(f"{FIN}/balance-sheet/").data
    earnings = {r["name"]: r["amount"] for r in bs["equity"]["rows"] if not r["account_id"]}
    assert earnings == {
        "Profit from earlier years (not closed)": D("400"),
        "Profit for the current year": D("250"),
    }
    assert bs["balanced"]
    # an earlier as_of date ignores later activity
    old = client.get(f"{FIN}/balance-sheet/?as_of={last_year}").data
    assert old["total_assets"] == D("400") and old["balanced"]


def test_pnl_rejects_reversed_range(client):
    r = client.get(f"{FIN}/profit-and-loss/?from=2026-02-01&to=2026-01-01")
    assert r.status_code == 400


def test_ar_aging_buckets(client, org, owner, customer):
    other = Customer.objects.create(organization=org, code="C2", name="Zed Mart")
    for amount, days_overdue in (("100", -5), ("200", 10), ("300", 45), ("400", 100)):
        service_invoice(
            org,
            owner,
            customer,
            amount,
            invoice_date=TODAY - dt.timedelta(days=max(days_overdue, 0) + 1),
            due_date=TODAY - dt.timedelta(days=days_overdue),
        )
    service_invoice(
        org,
        owner,
        other,
        "50",
        invoice_date=TODAY - dt.timedelta(days=70),
        due_date=TODAY - dt.timedelta(days=65),
    )
    r = client.get(f"{FIN}/ar-aging/")
    assert r.status_code == 200, r.data
    t = r.data["totals"]
    assert (t["current"], t["1_30"], t["31_60"], t["61_90"], t["over_90"]) == (
        D(100),
        D(200),
        D(300),
        D(50),
        D(400),
    )
    assert t["total"] == D(1050) and r.data["overdue_total"] == D(950)
    assert [c["name"] for c in r.data["customers"]] == ["Crescent Traders", "Zed Mart"]
    assert r.data["documents"][0]["days_overdue"] == 100


def test_ap_aging_and_permissions(org, owner, make_member, auth_client):
    sup = Supplier.objects.create(organization=org, code="S1", name="Paper Mills")
    expense_bill(
        org,
        owner,
        sup,
        "500",
        bill_date=TODAY - dt.timedelta(days=40),
        due_date=TODAY - dt.timedelta(days=35),
    )
    expense_bill(org, owner, sup, "120", bill_date=TODAY, due_date=TODAY + dt.timedelta(days=5))
    acct = auth_client(make_member(org, roles=["Accountant"]), org)
    r = acct.get(f"{FIN}/ap-aging/")
    assert r.status_code == 200
    assert r.data["totals"]["31_60"] == D(500) and r.data["totals"]["current"] == D(120)
    assert acct.get(f"{FIN}/ar-aging/").status_code == 200
    rep = auth_client(make_member(org, roles=["Sales Rep"]), org)
    assert rep.get(f"{FIN}/ar-aging/").status_code == 403
    mgr = auth_client(make_member(org, roles=["Sales Manager"]), org)
    assert mgr.get(f"{FIN}/ar-aging/").status_code == 200
    assert mgr.get(f"{FIN}/ap-aging/").status_code == 403
    buyer = auth_client(make_member(org, roles=["Purchasing Officer"]), org)
    assert buyer.get(f"{FIN}/ap-aging/").status_code == 200


def _overdue_events(org):
    return list(
        OutboxEvent.objects.filter(organization=org, event_type="finance.invoice_overdue")
        .order_by("occurred_at")
        .values_list("payload__number", "payload__reminder_stage")
    )


def test_overdue_job_emits_once_per_stage(org, owner, customer):
    due = TODAY - dt.timedelta(days=1)
    inv = service_invoice(
        org, owner, customer, "900", invoice_date=due - dt.timedelta(days=14), due_date=due
    )
    run = sales_services.emit_overdue_invoice_events
    assert run(organization=org, today=TODAY) == 1
    assert run(organization=org, today=TODAY) == 0  # same day again: nothing new
    assert run(organization=org, today=TODAY + dt.timedelta(days=3)) == 0  # still stage 1
    assert run(organization=org, today=TODAY + dt.timedelta(days=6)) == 1  # 7 days -> stage 7
    assert run(organization=org, today=TODAY + dt.timedelta(days=13)) == 1  # 14 days
    assert run(organization=org, today=TODAY + dt.timedelta(days=40)) == 0  # no stage after 14
    assert _overdue_events(org) == [(inv.number, 1), (inv.number, 7), (inv.number, 14)]
    ev = OutboxEvent.objects.filter(event_type="finance.invoice_overdue").first()
    assert ev.payload["customer"]["email"] == "ar@crescent.example"
    assert ev.payload["amount_due"] == "900.00"


def test_overdue_job_skips_missed_stages_and_paid_invoices(org, owner, customer):
    late = service_invoice(
        org,
        owner,
        customer,
        "100",
        invoice_date=TODAY - dt.timedelta(days=40),
        due_date=TODAY - dt.timedelta(days=20),
    )
    paid = service_invoice(
        org,
        owner,
        customer,
        "80",
        invoice_date=TODAY - dt.timedelta(days=40),
        due_date=TODAY - dt.timedelta(days=20),
    )
    sales_services.record_customer_payment(
        organization=org,
        actor=owner,
        data={
            "customer": customer,
            "payment_method": payment_method(org),
            "amount": D(80),
            "allocations": [{"invoice": paid, "amount": D(80)}],
        },
    )
    assert sales_services.emit_overdue_invoice_events(organization=org, today=TODAY) == 1
    assert _overdue_events(org) == [(late.number, 14)]


def test_overdue_celery_task_runs_for_every_active_org(org, owner, customer):
    from apps.sales.tasks import emit_overdue_invoice_events

    service_invoice(
        org,
        owner,
        customer,
        "10",
        invoice_date=TODAY - dt.timedelta(days=5),
        due_date=TODAY - dt.timedelta(days=2),
    )
    assert emit_overdue_invoice_events.delay().get() >= 1


def test_sales_summary_endpoint(client, org, owner, customer):
    p = make_product(org, sku="SVC-A", name="Consulting", product_type="service")
    service_invoice(org, owner, customer, "500", product=p)
    service_invoice(org, owner, customer, "300", product=p)
    r = client.get(f"/api/v1/sales/reports/summary/?from={TODAY}&to={TODAY}")
    assert r.status_code == 200, r.data
    assert r.data["revenue"] == D(800) and r.data["invoices"] == 2
    assert r.data["average_invoice_value"] == D("400.00")
    assert r.data["top_products"][0]["name"] == "Consulting"
    assert r.data["top_customers"][0]["revenue"] == D(800)
    assert r.data["previous"]["revenue"] == 0 and r.data["revenue_change_percent"] is None
    bad = client.get("/api/v1/sales/reports/summary/?from=2020-01-01&to=2026-01-01")
    assert bad.status_code == 400  # more than two years


def test_reports_are_tenant_scoped(client, org, owner, customer):
    other = OrganizationFactory()
    other_owner = other and owner  # same actor is fine for services; data is per org
    cust = Customer.objects.create(organization=other, code="X", name="Other Co")
    service_invoice(other, other_owner, cust, "999")
    assert client.get(f"{FIN}/ar-aging/").data["totals"]["total"] == 0
    assert client.get(f"{FIN}/profit-and-loss/").data["revenue"]["total"] == 0
    assert selectors.balance_sheet(org, TODAY)["total_assets"] == 0
