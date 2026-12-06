"""
Fill one organization with sample products, stock, customers and leads.

Development only. Everything goes through the real services, so the demo
data has proper journal entries, audit rows and stock movements, exactly as
if a user had typed it in. Safe to run once per organization (it stops if the
products already exist).

    python manage.py seed_demo_data --org-slug indus-traders --owner-email owner@indus.test

Lives in the demo app, the top import layer, because it uses both inventory
and crm (which must stay independent of each other).
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.accounts.models import User
from apps.crm import services as crm
from apps.inventory import services as inv
from apps.inventory.models import Product, ProductCategory, UnitOfMeasure, Warehouse
from apps.organizations.models import Organization

from ...money import add_price_scale, price_scaler

PRODUCTS = [
    # sku, name, category, uom, sale price, opening qty, opening cost, reorder level
    ("CH-EXEC", "Executive office chair", "Furniture", "pcs", "18500", "24", "11200", "8"),
    ("DK-150", "Office desk 150 cm", "Furniture", "pcs", "32000", "10", "21500", "4"),
    ("PR-A4-80", "A4 paper 80 gsm (ream)", "Stationery", "box", "1450", "300", "980", "100"),
    ("TN-85A", "Laser toner 85A", "Printer supplies", "pcs", "6900", "40", "4300", "12"),
    ("MN-24", '24" LED monitor', "Electronics", "pcs", "38500", "15", "29800", "5"),
]

CUSTOMERS = [
    ("Karachi Office Solutions", "accounts@kos.example", "30"),
    ("Lahore Stationers", "buy@lahorestationers.example", "15"),
    ("Margalla Tech", "procurement@margalla.example", "45"),
]

LEADS = [
    ("Furnish new Clifton branch", "Seaview Realty", "Hamza Iqbal", "Website", "650000"),
    ("Annual paper contract", "Ravi Textiles", "Sana Malik", "Referral", "420000"),
    ("Monitors for call centre", "Blue Line BPO", "Usman Tariq", "Exhibition", "1150000"),
]


class Command(BaseCommand):
    help = "Seed demo products, stock and CRM records into one organization (development only)."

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
        if Product.objects.filter(organization=org).exists():
            self.stdout.write("Products already exist; nothing to do.")
            return
        wh = Warehouse.objects.get(organization=org, is_default=True)
        branch = inv.save_warehouse(
            organization=org,
            actor=user,
            data={"code": "BR1", "name": "Branch store", "address": ""},
        )
        for sku, name, cat, uom, price, qty, cost, reorder in PRODUCTS:
            category, _ = ProductCategory.objects.get_or_create(organization=org, name=cat)
            p = inv.save_product(
                organization=org,
                actor=user,
                data={
                    "sku": sku,
                    "name": name,
                    "category": category,
                    "uom": UnitOfMeasure.objects.get(organization=org, code=uom),
                    "sale_price": m(price),
                    "standard_cost": m(cost),
                    "reorder_level": Decimal(reorder),
                    "reorder_quantity": Decimal(reorder) * 2,
                },
            )
            inv.record_opening_stock(
                organization=org,
                actor=user,
                product_id=p.pk,
                warehouse_id=wh.pk,
                quantity=qty,
                unit_cost=m(cost),
            )
        chairs = Product.objects.get(organization=org, sku="CH-EXEC")
        inv.transfer_stock(
            organization=org,
            actor=user,
            product_id=chairs.pk,
            from_warehouse_id=wh.pk,
            to_warehouse_id=branch.pk,
            quantity="6",
            reason="Stock for branch display",
        )
        toner = Product.objects.get(organization=org, sku="TN-85A")
        inv.adjust_stock(
            organization=org,
            actor=user,
            product_id=toner.pk,
            warehouse_id=wh.pk,
            quantity_change="-2",
            reason="Leaking cartridges found in count",
        )
        for name, email, terms in CUSTOMERS:
            crm.save_customer(
                organization=org,
                actor=user,
                data={"name": name, "email": email, "payment_terms_days": int(terms)},
            )
        for title, company, contact, source, value in LEADS:
            crm.save_lead(
                organization=org,
                actor=user,
                data={
                    "title": title,
                    "company_name": company,
                    "contact_name": contact,
                    "source": source,
                    "estimated_value": m(value),
                },
            )
        self.stdout.write(self.style.SUCCESS(f"Seeded demo data into {org.name}."))
