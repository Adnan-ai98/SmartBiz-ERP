from typing import Any

from django.core.management.base import BaseCommand

from apps.finance.receivers import seed_existing_orgs


class Command(BaseCommand):
    help = "Create missing default finance/inventory setup for every organization (idempotent)."

    def handle(self, *args: Any, **options: Any) -> None:
        seed_existing_orgs()
        self.stdout.write(self.style.SUCCESS("Defaults ensured for all organizations."))
