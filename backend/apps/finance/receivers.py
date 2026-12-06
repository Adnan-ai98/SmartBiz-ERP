"""Hooks into other apps' signals (keeps dependencies pointing one way)."""

from typing import Any

from django.dispatch import receiver

from apps.core.exceptions import BusinessRuleViolation
from apps.organizations.admin_services import base_currency_changing
from apps.organizations.signals import organization_created


@receiver(organization_created)
def seed_finance_for_new_org(sender: Any, organization: Any, **kwargs: Any) -> None:
    from .services import seed_organization_finance

    seed_organization_finance(organization)


@receiver(base_currency_changing)
def lock_currency_once_posted(
    sender: Any, organization: Any, new_currency: str, **kwargs: Any
) -> None:
    from .services import ledger_has_postings

    if ledger_has_postings(organization):
        raise BusinessRuleViolation(
            "The base currency can't change after journal entries are posted: every amount in the "
            "ledger is in the current currency.",
            code="currency_locked",
        )


def seed_existing_orgs(**kwargs: Any) -> None:
    """After migrate: give organizations created before this app existed their defaults."""
    from apps.organizations.models import Organization

    from .services import seed_organization_finance

    for org in Organization.objects.all():
        seed_organization_finance(org)
