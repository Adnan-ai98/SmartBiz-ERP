from django.apps import AppConfig


class InventoryConfig(AppConfig):
    name = "apps.inventory"
    label = "inventory"
    verbose_name = "Inventory"

    def ready(self) -> None:
        from django.db.models.signals import post_migrate

        from . import (
            permissions,  # noqa: F401
            receivers,
        )

        post_migrate.connect(receivers.seed_existing_orgs, sender=self)
