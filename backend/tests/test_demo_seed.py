"""The demo seeders run through the real services and leave the books balanced."""

from __future__ import annotations

import pytest
from django.core.management import call_command

from apps.finance.selectors import balance_sheet
from apps.hr.models import PayrollRun
from apps.inventory.selectors import inventory_reconciliation
from apps.organizations.services import local_today
from apps.procurement.selectors import payables_reconciliation
from apps.sales.models import CustomerInvoice
from apps.sales.selectors import receivables_reconciliation
from tests.factories import OrganizationFactory
from tests.flows import trial_balance_ok

pytestmark = pytest.mark.django_db


def test_seeders_create_documents_and_reconcile(make_member):
    org = OrganizationFactory(slug="demo-co")
    owner = make_member(org, owner=True)
    args = ["--org-slug", "demo-co", "--owner-email", owner.email]
    call_command("seed_demo_data", *args)
    call_command("seed_demo_documents", *args)
    call_command("seed_demo_documents", *args)  # second run is a no-op
    call_command("seed_demo_hr", *args)
    call_command("seed_demo_hr", *args)  # second run is a no-op
    call_command("seed_demo_projects", *args)
    call_command("seed_demo_projects", *args)  # second run is a no-op
    inv = CustomerInvoice.objects.filter(organization=org, sales_order__isnull=False).get()
    assert inv.status == "posted" and inv.payment_status == "partial"
    assert CustomerInvoice.objects.filter(organization=org).count() == 13  # + 12 weeks of service
    run = PayrollRun.objects.get(organization=org)
    assert run.status == "posted" and run.paid_at is not None
    assert run.payslips.count() == 5
    assert balance_sheet(org, local_today(org))["balanced"]
    assert receivables_reconciliation(org)["reconciled"]
    rec = payables_reconciliation(org)
    assert rec["payables"]["reconciled"] and rec["grni"]["reconciled"]
    assert inventory_reconciliation(org)["reconciled"]
    assert trial_balance_ok(org)
    from apps.projects.models import Project, TimeEntry
    from apps.sales.models import Quotation

    assert set(Quotation.objects.filter(organization=org).values_list("status", flat=True)) == {
        "accepted",
        "sent",
        "draft",
    }
    assert Project.objects.filter(organization=org).count() == 2
    assert TimeEntry.objects.filter(organization=org).count() == 6


def test_seed_demo_creates_both_organizations():
    from io import StringIO

    from apps.inventory.models import Product
    from apps.organizations.models import Membership, Organization

    call_command("seed_demo", "--password", "Demo-pass-2026", stdout=StringIO())
    call_command("seed_demo", "--password", "Demo-pass-2026", stdout=StringIO())  # re-runnable
    pk = Organization.objects.get(name="Indus Traders")
    us = Organization.objects.get(name="Hudson Supply Co")
    assert (pk.base_currency, pk.timezone, pk.fiscal_year_start_month) == ("PKR", "Asia/Karachi", 7)
    assert (us.base_currency, us.timezone, us.fiscal_year_start_month) == (
        "USD",
        "America/New_York",
        1,
    )
    chair = {o: Product.objects.get(organization=o, sku="CH-EXEC").sale_price for o in (pk, us)}
    assert chair[pk] == 18500 and chair[us] == 185
    for org in (pk, us):
        assert trial_balance_ok(org)
        viewer = Membership.objects.get(organization=org, user__email__startswith="viewer@")
        assert [r.name for r in viewer.roles.all()] == ["Viewer"]
