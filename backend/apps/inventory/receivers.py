from typing import Any

from django.dispatch import receiver

from apps.organizations.signals import organization_created


@receiver(organization_created)
def seed_inventory_for_new_org(sender: Any, organization: Any, **kwargs: Any) -> None:
    from .services import seed_organization_inventory

    seed_organization_inventory(organization)


def seed_existing_orgs(**kwargs: Any) -> None:
    from apps.organizations.models import Organization

    from .services import seed_organization_inventory

    for org in Organization.objects.all():
        seed_organization_inventory(org)
