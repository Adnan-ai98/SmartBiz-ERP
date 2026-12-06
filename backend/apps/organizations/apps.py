from django.apps import AppConfig


class OrganizationsConfig(AppConfig):
    name = "apps.organizations"
    label = "organizations"
    verbose_name = "Organizations"

    def ready(self) -> None:
        from django.db.models.signals import post_migrate

        from . import permissions  # noqa: F401  (registers admin.* codes)
        from .rbac import sync_after_migrate

        post_migrate.connect(sync_after_migrate, sender=self)
