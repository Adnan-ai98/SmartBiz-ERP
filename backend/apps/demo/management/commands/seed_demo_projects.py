"""
Phase 7 demo data: quotations (draft, sent, accepted into an order) and two
projects with members, a Kanban board and logged time.

Runs after the other seeders. Safe to run once per organization (stops if
projects already exist).

    python manage.py seed_demo_projects --org-slug indus-traders --owner-email owner@indus.test
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.accounts.models import User
from apps.crm.models import Customer
from apps.inventory.models import Product
from apps.organizations.models import Membership, Organization
from apps.organizations.services import local_today
from apps.projects import services as projects
from apps.projects.models import Project
from apps.sales import services as selling

from ...money import add_price_scale, price_scaler

ALL = {"projects.manage_project", "projects.view_project", "projects.log_time"}

BOARD = [
    ("Collect requirements from the client", "done", "high", 6),
    ("Design the showroom layout", "review", "high", 10),
    ("Order display furniture", "in_progress", "medium", 3),
    ("Arrange printing of brochures", "todo", "low", 0),
    ("Plan the opening event", "todo", "urgent", 0),
]


class Command(BaseCommand):
    help = "Seed demo quotations and projects (development only)."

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
        if Project.objects.filter(organization=org).exists():
            self.stdout.write("Projects already exist; nothing to do.")
            return
        customers = list(Customer.objects.filter(organization=org).order_by("code")[:3])
        products = {p.sku: p for p in Product.objects.filter(organization=org)}
        if len(customers) < 2 or "CH-EXEC" not in products:
            raise CommandError("Run seed_demo_data first.")
        ctx: dict[str, Any] = {"organization": org, "actor": user}
        today = local_today(org)

        # Quotations: one accepted into a draft order, one sent, one draft.
        def quote(customer: Any, lines: list[dict[str, Any]], **extra: Any) -> Any:
            return selling.save_quotation(
                **ctx,
                data={
                    "customer": customer,
                    "valid_until": today + dt.timedelta(days=30),
                    "lines": lines,
                    **extra,
                },
            )

        q1 = quote(
            customers[0],
            [{"product": products["CH-EXEC"], "quantity": 10}],
            customer_reference="RFQ-2201",
        )
        selling.send_quotation(**ctx, quotation_id=q1.pk)
        selling.accept_quotation(**ctx, quotation_id=q1.pk)
        q2 = quote(
            customers[1],
            [
                {"product": products["DK-150"], "quantity": 4},
                {"description": "Assembly and delivery", "quantity": 1, "unit_price": m(8000)},
            ],
        )
        selling.send_quotation(**ctx, quotation_id=q2.pk)
        quote(
            customers[-1],
            [{"product": products["CH-EXEC"], "quantity": 2}],
            notes="Waiting for the customer's final count",
        )

        # Projects
        showroom = projects.save_project(
            **ctx,
            data={
                "name": "New showroom fit-out",
                "description": "Furniture and branding for the client's new showroom.",
                "customer": customers[0],
                "status": "active",
                "start_date": today - dt.timedelta(days=21),
                "end_date": today + dt.timedelta(days=40),
                "budget": m(1500000),
            },
        )
        internal = projects.save_project(
            **ctx,
            data={
                "name": "Warehouse reorganisation",
                "visibility": "members",
                "status": "planned",
                "start_date": today + dt.timedelta(days=7),
                "budget": m(250000),
            },
        )
        rep = User.objects.filter(email__iexact="rep@indus.test").first()
        if rep and not Membership.objects.filter(organization=org, user=rep).exists():
            rep = None  # e.g. the second demo organization has no sales rep login
        if rep:
            projects.add_member(**ctx, project=showroom, user=rep, role="member")
        for title, status, priority, hours in BOARD:
            task = projects.create_task(
                **ctx,
                permissions=ALL,
                project=showroom,
                data={
                    "title": title,
                    "status": status,
                    "priority": priority,
                    "assignee": rep if (rep and status == "in_progress") else user,
                    "due_date": today
                    + dt.timedelta(days=7 * (BOARD.index((title, status, priority, hours)) + 1)),
                },
            )
            if hours:
                for back in range(1, 3):
                    projects.log_time(
                        **ctx,
                        data={
                            "task": task,
                            "work_date": today - dt.timedelta(days=back * 3),
                            "hours": Decimal(hours) / 2,
                            "note": "Demo entry",
                        },
                    )
        projects.create_task(
            **ctx, permissions=ALL, project=internal, data={"title": "Measure the racking space"}
        )
        self.stdout.write(self.style.SUCCESS(f"Seeded quotations and projects into {org.name}."))
