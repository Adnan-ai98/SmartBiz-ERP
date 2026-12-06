"""
One command for both demo organizations (Phase 8, DATABASE_SCHEMA §15):

- Indus Traders: PKR, Asia/Karachi, en-PK, fiscal year from July (primary demo).
- Hudson Supply Co: USD, America/New_York, en-US, calendar fiscal year, with the same
  scenario at 1/100 of the amounts, to show nothing is tied to one country.

Each organization gets an owner plus a read-only viewer login. Existing organizations
and users are reused, and each seeder skips data that is already there, so running it
twice is safe. Development and staging only.

    python manage.py seed_demo --password 'Demo-pass-2026'
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError

from apps.accounts.models import User
from apps.organizations.models import Membership, Organization, Role
from apps.organizations.services import create_organization


@dataclass(frozen=True)
class DemoOrg:
    name: str
    domain: str
    currency: str
    locale: str
    timezone: str
    fy_start_month: int
    price_scale: str


DEMO_ORGS = (
    DemoOrg("Indus Traders", "indus.test", "PKR", "en-PK", "Asia/Karachi", 7, "1"),
    DemoOrg("Hudson Supply Co", "hudson.test", "USD", "en-US", "America/New_York", 1, "0.01"),
)
SEEDERS = ("seed_demo_data", "seed_demo_documents", "seed_demo_hr", "seed_demo_projects")


class Command(BaseCommand):
    help = "Create and fill both demo organizations (development and staging only)."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument("--password", required=True, help="Password for new demo logins.")

    def handle(self, *args: Any, **o: Any) -> None:
        if len(o["password"]) < 10:
            raise CommandError("Use a password of at least 10 characters.")
        for d in DEMO_ORGS:
            owner = self._user(f"owner@{d.domain}", o["password"], f"{d.name} owner")
            org = Organization.objects.filter(name=d.name).first()
            if org is None:
                org = create_organization(
                    owner=owner,
                    name=d.name,
                    base_currency=d.currency,
                    locale=d.locale,
                    timezone_name=d.timezone,
                    fiscal_year_start_month=d.fy_start_month,
                )
            elif not Membership.objects.filter(
                organization=org, user=owner, is_owner=True
            ).exists():
                raise CommandError(f"{d.name} exists with another owner; not touching it.")
            viewer = self._user(f"viewer@{d.domain}", o["password"], "Read-only demo")
            m, _ = Membership.objects.get_or_create(
                organization=org, user=viewer, defaults={"status": "active"}
            )
            m.roles.set(Role.objects.filter(organization=org, name="Viewer"))
            for seeder in SEEDERS:
                call_command(
                    seeder,
                    org_slug=org.slug,
                    owner_email=owner.email,
                    price_scale=d.price_scale,
                    stdout=self.stdout,
                )
            self.stdout.write(
                self.style.SUCCESS(
                    f"{d.name} ({d.currency}): owner@{d.domain}, viewer@{d.domain} (read-only)"
                )
            )

    @staticmethod
    def _user(email: str, password: str, name: str) -> User:
        user = User.objects.filter(email__iexact=email).first()
        return user or User.objects.create_user(email, password, full_name=name)
