"""
Create an organization plus an owner user for local development.

Example (the first demo organization, Pakistani trading company):
    python manage.py create_dev_org --name "Indus Traders" \
        --owner-email owner@indus.test --password "change-me-please" \
        --currency PKR --locale en-PK --timezone Asia/Karachi --fy-start-month 7
"""

from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.accounts.models import User
from apps.core.exceptions import ValidationFailed
from apps.organizations.services import create_organization


class Command(BaseCommand):
    help = "Create an organization and its owner (development only)."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument("--name", required=True)
        parser.add_argument("--owner-email", required=True)
        parser.add_argument("--password", required=True)
        parser.add_argument("--owner-name", default="")
        parser.add_argument("--currency", required=True, help="ISO 4217, e.g. PKR")
        parser.add_argument("--locale", required=True, help="e.g. en-PK")
        parser.add_argument("--timezone", required=True, help="IANA, e.g. Asia/Karachi")
        parser.add_argument("--fy-start-month", type=int, required=True)

    @transaction.atomic
    def handle(self, *args: Any, **o: Any) -> None:
        user = User.objects.filter(email__iexact=o["owner_email"]).first()
        if user is None:
            user = User.objects.create_user(
                o["owner_email"], o["password"], full_name=o["owner_name"]
            )
        try:
            org = create_organization(
                owner=user,
                name=o["name"],
                base_currency=o["currency"],
                locale=o["locale"],
                timezone_name=o["timezone"],
                fiscal_year_start_month=o["fy_start_month"],
            )
        except ValidationFailed as exc:
            raise CommandError(f"Invalid organization: {exc.field_errors}") from exc
        self.stdout.write(
            self.style.SUCCESS(f"Created {org.name} ({org.id}) owned by {user.email}")
        )
