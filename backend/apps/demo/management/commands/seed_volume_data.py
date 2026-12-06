"""
Performance dataset (Phase 7, NFR-07): a separate organization with tens of
thousands of rows, for the load test and the EXPLAIN review.

Rows are bulk-inserted for speed, but kept consistent: every posted invoice has
a balanced journal entry (Dr receivables / Cr revenue) and stock movements
carry correct running balances, so reports and dashboards return real
numbers. Never run against an organization you care about: it always creates
a new one.

    python manage.py seed_volume_data --owner-email owner@indus.test --invoices 20000
"""

from __future__ import annotations

import datetime as dt
import random
import time
from decimal import Decimal
from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.crm.models import Customer
from apps.finance.models import (
    Account,
    AccountingPeriod,
    EntryStatus,
    Journal,
    JournalEntry,
    JournalLine,
)
from apps.finance.services import ensure_fiscal_year
from apps.inventory.models import (
    MovementType,
    Product,
    StockLevel,
    StockMovement,
    UnitOfMeasure,
    Warehouse,
)
from apps.organizations.services import create_organization, local_today
from apps.sales.models import CustomerInvoice, CustomerInvoiceLine, DocStatus, SalesOrder

D = Decimal


class Command(BaseCommand):
    help = "Create a large performance-test organization (development only)."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument("--owner-email", required=True)
        parser.add_argument("--name", default="Volume Test Co")
        parser.add_argument("--customers", type=int, default=5000)
        parser.add_argument("--products", type=int, default=2000)
        parser.add_argument("--invoices", type=int, default=20000)
        parser.add_argument("--movements", type=int, default=50000)
        parser.add_argument("--orders", type=int, default=20000)

    @transaction.atomic  # all or nothing: a failed run leaves no half-built organization
    def handle(self, *args: Any, **o: Any) -> None:
        owner = User.objects.filter(email__iexact=o["owner_email"]).first()
        if owner is None:
            raise CommandError("Owner user not found.")
        rnd = random.Random(7)  # noqa: S311  (repeatable test data, not security)
        started = time.monotonic()
        org = create_organization(
            owner=owner,
            name=f"{o['name']} {timezone.now():%H%M%S}",
            base_currency="USD",
            locale="en-US",
            timezone_name="America/New_York",
            fiscal_year_start_month=1,
        )
        today = local_today(org)
        days = 365
        for back in (0, days):
            ensure_fiscal_year(org, today - dt.timedelta(days=back))
        uom = UnitOfMeasure.objects.filter(organization=org).first()
        wh = Warehouse.objects.filter(organization=org).first()

        customers = Customer.objects.bulk_create(
            [
                Customer(organization=org, code=f"C{i:06d}", name=f"Customer {i:05d}")
                for i in range(o["customers"])
            ],
            batch_size=2000,
        )
        products = Product.objects.bulk_create(
            [
                Product(
                    organization=org,
                    sku=f"P{i:06d}",
                    name=f"Product {i:05d}",
                    uom=uom,
                    sale_price=D(rnd.randint(5, 500)),
                    reorder_level=D(20),
                )
                for i in range(o["products"])
            ],
            batch_size=2000,
        )
        self.stdout.write(f"customers/products: {time.monotonic() - started:.1f}s")

        # Stock: receipts and issues per product with exact running balances.
        movements, levels = [], []
        per_product = max(1, o["movements"] // len(products))
        for p in products:
            qty, value = D(0), D(0)
            for k in range(per_product):
                day = today - dt.timedelta(days=days - k * (days // per_product))
                if qty < 30 or k % 3 == 0:
                    q, cost = D(rnd.randint(20, 80)), D(rnd.randint(2, 200))
                    val = q * cost
                    mtype = MovementType.RECEIPT
                else:
                    q = -D(rnd.randint(1, int(min(qty, D(20)))))
                    cost = (value / qty).quantize(D("0.0001"))
                    val = (q * cost).quantize(D("0.01"))
                    mtype = MovementType.ISSUE
                qty, value = qty + q, value + val
                movements.append(
                    StockMovement(
                        organization=org,
                        product=p,
                        warehouse=wh,
                        movement_type=mtype,
                        quantity=q,
                        unit_cost=cost,
                        total_cost=val,
                        balance_after=qty,
                        value_after=value,
                        movement_date=day,
                        source_type="volume_seed",
                    )
                )
            levels.append(
                StockLevel(
                    organization=org,
                    product=p,
                    warehouse=wh,
                    quantity_on_hand=qty,
                    average_cost=(value / qty).quantize(D("0.0001")) if qty else D(0),
                    stock_value=value,
                )
            )
        StockMovement.objects.bulk_create(movements, batch_size=5000)
        StockLevel.objects.bulk_create(levels, batch_size=5000)
        self.stdout.write(f"stock ({len(movements)} movements): {time.monotonic() - started:.1f}s")

        # Sales orders (confirmed) and posted invoices with balanced journal entries.
        SalesOrder.objects.bulk_create(
            [
                SalesOrder(
                    organization=org,
                    number=f"SO-V-{i:06d}",
                    customer=rnd.choice(customers),
                    warehouse=wh,
                    status="confirmed" if i % 4 else "closed",
                    order_date=today - dt.timedelta(days=rnd.randint(0, days)),
                    subtotal=D(100),
                    grand_total=D(100),
                )
                for i in range(o["orders"])
            ],
            batch_size=5000,
        )
        journal = Journal.objects.filter(organization=org).order_by("code").first()
        ar = Account.objects.get(organization=org, code="1200")
        revenue = Account.objects.get(organization=org, code="4000")
        periods = list(AccountingPeriod.objects.filter(organization=org))

        def period_for(day: dt.date) -> Any:
            return next(p for p in periods if p.start_date <= day <= p.end_date)

        invoices, inv_lines, entries, lines = [], [], [], []
        now = timezone.now()
        for i in range(o["invoices"]):
            day = today - dt.timedelta(days=rnd.randint(0, days))
            amount = D(rnd.randint(50, 5000))
            cust, prod = rnd.choice(customers), rnd.choice(products)
            entry = JournalEntry(
                organization=org,
                journal=journal,
                number=f"JV-V-{i:06d}",
                entry_date=day,
                period=period_for(day),
                status=EntryStatus.DRAFT,  # posted below, after its lines exist
                memo="Volume test invoice",
                source_type="volume_seed",
                posted_at=now,
            )
            entries.append(entry)
            lines += [
                JournalLine(organization=org, entry=entry, line_no=1, account=ar, debit=amount),
                JournalLine(
                    organization=org, entry=entry, line_no=2, account=revenue, credit=amount
                ),
            ]
            paid = amount if i % 3 else D(0)
            inv = CustomerInvoice(
                organization=org,
                number=f"INV-V-{i:06d}",
                customer=cust,
                status=DocStatus.POSTED,
                invoice_date=day,
                due_date=day + dt.timedelta(days=30),
                subtotal=amount,
                grand_total=amount,
                amount_paid=paid,
                payment_status="paid" if paid else "unpaid",
                journal_entry=entry,
                posted_at=now,
            )
            invoices.append(inv)
            inv_lines.append(
                CustomerInvoiceLine(
                    organization=org,
                    invoice=inv,
                    line_no=1,
                    product=prod,
                    description=prod.name,
                    quantity=D(1),
                    unit_price=amount,
                    subtotal=amount,
                    total=amount,
                )
            )
        # The balance check is a deferred constraint trigger: it runs at commit.
        JournalEntry.objects.bulk_create(entries, batch_size=5000)
        JournalLine.objects.bulk_create(lines, batch_size=5000)
        JournalEntry.objects.filter(organization=org, source_type="volume_seed").update(
            status=EntryStatus.POSTED
        )
        CustomerInvoice.objects.bulk_create(invoices, batch_size=5000)
        CustomerInvoiceLine.objects.bulk_create(inv_lines, batch_size=5000)
        self.stdout.write(
            self.style.SUCCESS(
                f"Created {org.name} ({org.pk}) in {time.monotonic() - started:.1f}s: "
                f"{len(customers)} customers, {len(products)} products, {len(movements)} "
                f"movements, {o['orders']} orders, {len(invoices)} invoices."
            )
        )
