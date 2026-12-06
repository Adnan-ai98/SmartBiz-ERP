"""Shared factory_boy factories. Defaults are neutral, not tied to any country."""

from typing import Any

import factory

from apps.accounts.models import User
from apps.organizations.models import Membership, Organization


class UserFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = User
        skip_postgeneration_save = True

    email = factory.Sequence(lambda n: f"user{n}@example.test")
    full_name = factory.Faker("name")
    password = factory.PostGenerationMethodCall("set_password", "Str0ng-pass-123")

    @factory.post_generation
    def _save(obj: Any, create: bool, extracted: Any, **kwargs: Any) -> None:
        if create:
            obj.save()


class OrganizationFactory(factory.django.DjangoModelFactory):
    """Creates an org with its default roles (like the real create service)."""

    class Meta:
        model = Organization
        skip_postgeneration_save = True

    name = factory.Sequence(lambda n: f"Organization {n}")
    slug = factory.Sequence(lambda n: f"org-{n}")
    base_currency = "USD"
    locale = "en-US"
    timezone = "UTC"
    fiscal_year_start_month = 1

    @factory.post_generation
    def default_roles(obj: Any, create: bool, extracted: Any, **kwargs: Any) -> None:
        if create:
            from apps.organizations.rbac import ensure_default_roles

            ensure_default_roles(obj)

    @factory.post_generation
    def module_defaults(obj: Any, create: bool, extracted: Any, **kwargs: Any) -> None:
        # Same hook the real create_organization fires: chart of accounts, warehouse, units...
        if create:
            from apps.organizations.signals import organization_created

            organization_created.send(sender=Organization, organization=obj, owner=None)


class MembershipFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = Membership

    user = factory.SubFactory(UserFactory)
    organization = factory.SubFactory(OrganizationFactory)
    status = Membership.Status.ACTIVE
    is_owner = False
