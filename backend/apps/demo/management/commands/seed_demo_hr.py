"""
Phase 5-6 demo data: departments, employees, leave, salary structures, a posted
and paid payroll for last month, twelve weeks of service sales (so the forecast
has history), a purchase request and an (inactive) n8n webhook.

Runs after ``seed_demo_data`` and ``seed_demo_documents``. Existing members
(owner@, rep@, accountant@...) are linked to employee profiles when found.
Safe to run once per organization (stops if employees already exist).

    python manage.py seed_demo_hr --org-slug indus-traders --owner-email owner@indus.test
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.accounts.models import User
from apps.automation import services as automation
from apps.crm.models import Customer
from apps.finance.models import Account, PaymentMethod
from apps.finance.services import ensure_fiscal_year
from apps.hr import services as hr
from apps.hr.models import Employee
from apps.inventory import services as inventory
from apps.inventory.models import Product, UnitOfMeasure
from apps.organizations.models import Membership, Organization
from apps.organizations.services import local_today
from apps.procurement import services as buying
from apps.sales import services as selling

from ...money import add_price_scale, price_scaler

D = Decimal

DEPARTMENTS = ["Management", "Sales", "Accounts", "Warehouse"]
DESIGNATIONS = ["General Manager", "Sales Executive", "Accountant", "Storekeeper"]
# first, last, email (login to link, if it exists), department, designation, basic, joined
EMPLOYEES = [
    ("Imran", "Qureshi", "owner@indus.test", "Management", "General Manager", 350000, "2019-07-01"),
    ("Sana", "Malik", "rep@indus.test", "Sales", "Sales Executive", 120000, "2022-03-15"),
    ("Bilal", "Ahmed", "accountant@indus.test", "Accounts", "Accountant", 140000, "2021-09-01"),
    ("Hira", "Siddiqui", "", "Sales", "Sales Executive", 110000, "2023-11-01"),
    ("Kamran", "Javed", "", "Warehouse", "Storekeeper", 75000, "2020-01-10"),
]


class Command(BaseCommand):
    help = "Seed demo HR, payroll, sales history and automation data (development only)."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument("--org-slug", required=True)
        parser.add_argument("--owner-email", required=True)
        add_price_scale(parser)

    @transaction.atomic
    def handle(self, *args: Any, **o: Any) -> None:
        org = Organization.objects.filter(slug=o["org_slug"]).first()
        user = User.objects.filter(email__iexact=o["owner_email"]).first()
        if org is None or user is None:
            raise CommandError("Organization or user not found.")
        if Employee.objects.filter(organization=org).exists():
            self.stdout.write("Employees already exist; nothing to do.")
            return
        if not Customer.objects.filter(organization=org).exists():
            raise CommandError("Run seed_demo_data first.")
        ctx: dict[str, Any] = {"organization": org, "actor": user}
        self.m = price_scaler(o)
        today = local_today(org)
        self._hr(org, ctx, today)
        self._sales_history(org, ctx, today)
        self._automation(org, ctx, user)
        self.stdout.write(self.style.SUCCESS(f"Seeded HR, payroll and automation into {org.name}."))

    # ------------------------------------------------------------------ HR
    def _hr(self, org: Organization, ctx: dict[str, Any], today: dt.date) -> None:
        depts = {n: hr.save_department(**ctx, data={"name": n}) for n in DEPARTMENTS}
        titles = {t: hr.save_designation(**ctx, data={"title": t}) for t in DESIGNATIONS}
        members = {
            m.user.email.lower(): m.user
            for m in Membership.objects.filter(organization=org).select_related("user")
        }
        emps: dict[str, Employee] = {}
        for first, last, email, dept, title, _basic, joined in EMPLOYEES:
            emps[first] = hr.save_employee(
                **ctx,
                data={
                    "first_name": first,
                    "last_name": last,
                    "work_email": email or f"{first.lower()}@indus.test",
                    "department": depts[dept],
                    "designation": titles[title],
                    "date_of_joining": dt.date.fromisoformat(joined),
                    "status": "active",
                    "user": members.get(email) if email else None,
                },
            )
        gm = emps["Imran"]
        for first in ("Sana", "Bilal", "Hira", "Kamran"):
            hr.save_employee(**ctx, data={"manager": gm}, employee=emps[first])
        hr.save_employee(**ctx, data={"manager": emps["Sana"]}, employee=emps["Hira"])
        hr.save_department(**ctx, data={"manager": gm}, obj=depts["Management"])

        annual = hr.save_leave_type(**ctx, data={"name": "Annual leave", "annual_allocation": 14})
        hr.save_leave_type(**ctx, data={"name": "Sick leave", "annual_allocation": 8})
        unpaid = hr.save_leave_type(
            **ctx, data={"name": "Unpaid leave", "annual_allocation": 0, "is_paid": False}
        )

        tax_acc, _ = Account.objects.get_or_create(
            organization=org,
            code="2160",
            defaults={
                "name": "Income Tax Withheld",
                "account_type": "liability",
                "subtype": "payroll",
            },
        )
        house = hr.save_component(
            **ctx,
            data={
                "name": "House rent allowance",
                "component_type": "earning",
                "calc_type": "percent_of_basic",
            },
        )
        transport = hr.save_component(
            **ctx,
            data={"name": "Transport allowance", "component_type": "earning", "calc_type": "fixed"},
        )
        tax = hr.save_component(
            **ctx,
            data={
                "name": "Income tax withheld",
                "component_type": "deduction",
                "calc_type": "percent_of_basic",
                "liability_account": tax_acc,
            },
        )
        provident = hr.save_component(
            **ctx,
            data={
                "name": "Provident fund",
                "component_type": "deduction",
                "calc_type": "percent_of_basic",
            },
        )
        for first, _l, _e, _d, _t, basic, joined in EMPLOYEES:
            hr.save_salary_structure(
                **ctx,
                employee_id=emps[first].pk,
                data={
                    "effective_from": dt.date.fromisoformat(joined),
                    "basic_monthly": self.m(basic),
                    "lines": [
                        {"component": house, "amount_or_percent": D(40)},
                        {"component": transport, "amount_or_percent": self.m(8000)},
                        {"component": tax, "amount_or_percent": D(5)},
                        {"component": provident, "amount_or_percent": D(6)},
                    ],
                },
            )

        # Leave: Kamran took 2 unpaid days last month (shows on his payslip),
        # Sana has approved annual leave coming up, Hira has a pending request.
        first_of_month = today.replace(day=1)
        last_start = (first_of_month - dt.timedelta(days=1)).replace(day=1)
        last_end = first_of_month - dt.timedelta(days=1)
        ensure_fiscal_year(org, last_start)
        k = hr.request_leave(
            **ctx,
            employee=emps["Kamran"],
            data={
                "leave_type": unpaid,
                "start_date": last_start + dt.timedelta(days=9),
                "end_date": last_start + dt.timedelta(days=10),
                "reason": "Family matter",
            },
        )
        perms = frozenset({"hr.approve_leave"})
        hr.decide_leave(**ctx, permissions=perms, request_id=k.pk, approve=True)
        s = hr.request_leave(
            **ctx,
            employee=emps["Sana"],
            data={
                "leave_type": annual,
                "start_date": today + dt.timedelta(days=12),
                "end_date": today + dt.timedelta(days=14),
                "reason": "Wedding",
            },
        )
        hr.decide_leave(**ctx, permissions=perms, request_id=s.pk, approve=True)
        hr.request_leave(
            **ctx,
            employee=emps["Hira"],
            data={
                "leave_type": annual,
                "start_date": today + dt.timedelta(days=20),
                "end_date": today + dt.timedelta(days=21),
                "reason": "Travel",
            },
        )

        run = hr.create_payroll_run(**ctx, period_start=last_start, period_end=last_end)
        hr.compute_payroll(**ctx, run_id=run.pk)
        hr.approve_payroll(**ctx, run_id=run.pk)
        hr.post_payroll(**ctx, run_id=run.pk)
        bank = PaymentMethod.objects.filter(organization=org, category="bank_transfer").first()
        if bank is not None:
            hr.pay_payroll(**ctx, run_id=run.pk, payment_method=bank, payment_date=last_end)

    # ------------------------------------------------------------------ sales history
    def _sales_history(self, org: Organization, ctx: dict[str, Any], today: dt.date) -> None:
        """Twelve weeks of installation/support invoices (service lines need no
        delivery), a slight upward trend, so forecasts and summaries have data."""
        svc = inventory.save_product(
            **ctx,
            data={
                "sku": "SVC-SETUP",
                "name": "Office setup & installation",
                "product_type": "service",
                "uom": UnitOfMeasure.objects.filter(organization=org).first(),
                "sale_price": self.m(15000),
            },
        )
        customers = list(Customer.objects.filter(organization=org).order_by("code"))
        for weeks_ago in range(12, 0, -1):
            day = today - dt.timedelta(days=7 * weeks_ago)
            ensure_fiscal_year(org, day)
            qty = D(2 + (12 - weeks_ago) // 3)
            customer = customers[weeks_ago % len(customers)]
            inv = selling.save_invoice(
                **ctx,
                data={
                    "customer": customer,
                    "invoice_date": day,
                    "due_date": day + dt.timedelta(days=customer.payment_terms_days or 15),
                    "lines": [{"product": svc, "quantity": qty, "unit_price": self.m(15000)}],
                },
            )
            selling.post_invoice(**ctx, invoice_id=inv.pk)

    # ------------------------------------------------------------------ automation
    def _automation(self, org: Organization, ctx: dict[str, Any], user: User) -> None:
        paper = Product.objects.filter(organization=org, sku="PR-A4-80").first()
        if paper is not None:
            pr = buying.save_purchase_request(
                **ctx,
                data={
                    "justification": "Monthly paper top-up for the warehouse",
                    "lines": [{"product": paper, "quantity": D(100)}],
                },
            )
            buying.submit_purchase_request(**ctx, request_id=pr.pk)
        # Plain http is only accepted where AUTOMATION_ALLOW_HTTP is on (development).
        local = getattr(settings, "AUTOMATION_ALLOW_HTTP", False)
        automation.save_subscription(
            **ctx,
            data={
                "name": "Local n8n (all events)" if local else "Sample n8n webhook",
                "target_url": "http://localhost:5678/webhook/smartbiz"
                if local
                else "https://n8n.example.com/webhook/smartbiz",
                "event_types": ["*"],
                "is_active": False,  # switch on once n8n is running locally
            },
        )
