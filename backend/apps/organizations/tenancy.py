"""
Multi-tenancy building blocks (decision D1: shared schema + organization_id).

Everything a business app needs to stay inside its tenant lives here:

- ``TenantModel``: abstract base adding ``organization`` and audit columns.
- ``TenantQuerySet``: ``Model.objects.for_org(org)`` is the normal way to query.
- ``TenantPrimaryKeyRelatedField``: a serializer FK field that only accepts IDs
  from the current organization (layer 3 of the defence in depth).
- ``TenantScopedViewSetMixin``: always filters by ``request.organization`` and
  stamps it on create (layer 2). The request context itself is resolved in
  Phase 2 (``OrganizationContext``).

It lives in ``organizations`` and not in ``core`` so ``core`` never depends on a
model, which keeps the app dependency graph free of cycles.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from django.conf import settings
from django.db import models
from rest_framework import serializers

from apps.core.ids import new_uuid

if TYPE_CHECKING:
    from .models import Organization


class TenantQuerySet(models.QuerySet):
    def for_org(self, organization: Organization | Any) -> TenantQuerySet:
        """Filter to one organization. Accepts an Organization or its id."""
        if organization is None:
            raise ValueError("organization is required for tenant queries")
        org_id = getattr(organization, "pk", organization)
        return self.filter(organization_id=org_id)


class TenantManager(models.Manager.from_queryset(TenantQuerySet)):  # type: ignore[misc]
    pass


class TenantModel(models.Model):
    id = models.UUIDField(primary_key=True, default=new_uuid, editable=False)
    organization = models.ForeignKey(
        "organizations.Organization", on_delete=models.RESTRICT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    objects = TenantManager()

    class Meta:
        abstract = True

    def assert_same_org(self, *others: TenantModel | None) -> None:
        """Raise if any related tenant object belongs to a different organization.

        Services call this before linking objects, as a last check behind the
        serializer validation.
        """
        from apps.core.exceptions import NotFound

        for other in others:
            if other is not None and other.organization_id != self.organization_id:
                raise NotFound()


class TenantPrimaryKeyRelatedField(serializers.PrimaryKeyRelatedField):
    """PrimaryKeyRelatedField restricted to the request's organization.

    Guessing another tenant's UUID gives the same "does not exist" error as a
    random UUID, so it doesn't even reveal that the object exists.
    """

    def get_queryset(self) -> models.QuerySet:
        qs = super().get_queryset()
        assert qs is not None
        organization = self.context.get("organization")
        if organization is None:
            request = self.context.get("request")
            organization = getattr(request, "organization", None)
        if organization is None:
            # Fail closed: without a tenant there is nothing you may reference.
            return qs.none()
        return qs.filter(organization=organization)


class TenantScopedViewSetMixin:
    """Mix into a DRF GenericViewSet. Requires ``request.organization``."""

    request: Any

    def get_queryset(self) -> models.QuerySet:
        qs = super().get_queryset()  # type: ignore[misc]
        return qs.filter(organization=self.request.organization)

    def get_serializer_context(self) -> dict[str, Any]:
        ctx = super().get_serializer_context()  # type: ignore[misc]
        ctx["organization"] = getattr(self.request, "organization", None)
        return ctx

    def perform_create(self, serializer: serializers.BaseSerializer) -> None:
        serializer.save(
            organization=self.request.organization,
            created_by=self.request.user,
            updated_by=self.request.user,
        )

    def perform_update(self, serializer: serializers.BaseSerializer) -> None:
        serializer.save(updated_by=self.request.user)
