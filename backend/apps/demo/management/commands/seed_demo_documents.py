"""
Phase 4 demo data: suppliers and a few purchase and sales documents.

Runs after ``seed_demo_data`` (it needs the demo products and customers).
Everything goes through the real services, so receipts, deliveries, bills,
invoices and payments all have their journal entries. Safe to run once per
organization (it stops if suppliers already exist).

    python manage.py seed_demo_documents --org-slug indus-traders --owner-email owner@indus.test
"""

from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.accounts.models import User
from apps.crm.models import Customer
from apps.finance.models import PaymentMethod
from apps.inventory.models import Product
from apps.organizations.models import Organization
from apps.procurement import services as buy
from apps.procurement.models import Supplier
from apps.sales import services as sell

from ...money import add_price_scale, price_scaler

SUPPLIERS = [
    ("Habib Furniture Works", "sales@habibfurniture.example", 30),
    ("Paper Mills Ltd", "orders@papermills.example", 15),
    ("Digital Imports", "trade@digitalimports.example", 45),
]


class Command(BaseCommand):
    help = "Seed demo suppliers, purchases and sales documents (development only)."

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
        m = price_scaler(o)
        if Supplier.objects.filter(organization=org).exists():
            self.stdout.write("Suppliers already exist; nothing to do.")
            return
        products = {p.sku: p for p in Product.objects.filter(organization=org)}
        if "PR-A4-80" not in products or not Customer.objects.filter(organization=org).exists():
            raise CommandError("Run seed_demo_data first.")
        ctx: dict[str, Any] = {"organization": org, "actor": user}
        sup = {
            name: buy.save_supplier(
                **ctx, data={"name": name, "email": email, "payment_terms_days": terms}
            )
            for name, email, terms in SUPPLIERS
        }
        bank = PaymentMethod.objects.filter(organization=org, category="bank_transfer").first()

        # Purchase: 200 reams ordered, 120 received, bill for what was received.
        po = buy.save_purchase_order(
            **ctx,
            data={
                "supplier": sup["Paper Mills Ltd"],
                "supplier_reference": "Quote PM-4471",
                "lines": [{"product": products["PR-A4-80"], "quantity": 200, "unit_cost": m(1000)}],
            },
        )
        buy.confirm_purchase_order(**ctx, order_id=po.pk)
        line = po.lines.get()
        grn = buy.create_receipt(
            **ctx, order_id=po.pk, data={"lines": [{"order_line": line, "quantity": 120}]}
        )
        buy.post_receipt(**ctx, receipt_id=grn.pk)
        bill = buy.create_bill_from_order(
            **ctx, order_id=po.pk, data={"supplier_reference": "PM-INV-9012"}
        )
        buy.post_bill(**ctx, bill_id=bill.pk)

        # A draft PO for monitors, waiting to be confirmed.
        buy.save_purchase_order(
            **ctx,
            data={
                "supplier": sup["Digital Imports"],
                "lines": [{"product": products["MN-24"], "quantity": 10, "unit_cost": m(29500)}],
            },
        )

        # Sale: 6 chairs + 2 desks, partly delivered, invoiced and partly paid.
        customer = Customer.objects.filter(organization=org).order_by("code").first()
        so = sell.save_sales_order(
            **ctx,
            data={
                "customer": customer,
                "customer_reference": "PO-KOS-118",
                "lines": [
                    {"product": products["CH-EXEC"], "quantity": 6},
                    {"product": products["DK-150"], "quantity": 2},
                ],
            },
        )
        sell.confirm_sales_order(**ctx, order_id=so.pk)
        chairs = so.lines.get(product=products["CH-EXEC"])
        dn = sell.create_delivery(
            **ctx, order_id=so.pk, data={"lines": [{"order_line": chairs, "quantity": 4}]}
        )
        sell.post_delivery(**ctx, delivery_id=dn.pk)
        inv = sell.create_invoice_from_order(**ctx, order_id=so.pk, data={})
        inv = sell.post_invoice(**ctx, invoice_id=inv.pk)
        sell.record_customer_payment(
            **ctx,
            data={
                "customer": customer,
                "payment_method": bank,
                "amount": m(30000),
                "reference": "Online transfer",
                "allocations": [{"invoice": inv, "amount": m(30000)}],
            },
        )
        self.stdout.write(
            self.style.SUCCESS(f"Seeded purchase and sales documents into {org.name}.")
        )
