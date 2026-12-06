from django.apps import AppConfig


class FinanceConfig(AppConfig):
    name = "apps.finance"
    label = "finance"
    verbose_name = "Finance & Accounting"

    def ready(self) -> None:
        from django.db.models.signals import post_migrate

        from . import (
            permissions,  # noqa: F401
            receivers,
        )

        post_migrate.connect(receivers.seed_existing_orgs, sender=self)
