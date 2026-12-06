from typing import Any

from django.core.management.base import BaseCommand

from apps.organizations.rbac import sync_permissions


class Command(BaseCommand):
    help = "Sync permission codes from code into the database and refresh system roles."

    def handle(self, *args: Any, **options: Any) -> None:
        result = sync_permissions()
        self.stdout.write(self.style.SUCCESS(f"Permissions synced: {result}"))
