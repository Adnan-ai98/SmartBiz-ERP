"""
Tenant context for API requests (defence layers 1 and 2, SYSTEM_ARCHITECTURE §4.3).

``OrganizationContextMixin`` runs right after authentication on every
tenant-scoped view:

1. reads ``X-Organization-ID`` (missing -> 400 ``organization_required``),
2. loads the caller's *active* membership in that *active* organization
   (anything else -> 404, so other tenants' existence is never revealed),
3. attaches ``request.organization``, ``request.membership`` and
   ``request.permissions`` for the rest of the request.

``HasOrgPermission`` then checks the codes a view declares per action in
``required_permissions``. A view that forgets to declare its action is denied
(fail closed), not allowed.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Any, cast

from rest_framework import viewsets
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.request import Request
from rest_framework.views import APIView

from apps.core.exceptions import ApplicationError, NotFound

from .rbac import effective_permissions
from .selectors import get_active_membership
from .tenancy import TenantScopedViewSetMixin

if TYPE_CHECKING:
    from apps.accounts.models import User

    from .models import Membership, Organization

ORG_HEADER = "X-Organization-ID"


class OrganizationRequired(ApplicationError):
    status_code = 400
    code = "organization_required"
    default_message = "Send the X-Organization-ID header to choose an organization."


def resolve_organization(request: Request) -> None:
    raw = request.headers.get(ORG_HEADER, "").strip()
    if not raw:
        raise OrganizationRequired()
    try:
        org_id = uuid.UUID(raw)
    except ValueError as exc:
        raise NotFound("Organization not found.") from exc
    membership = get_active_membership(user=current_user(request), organization_id=str(org_id))
    if membership is None:
        raise NotFound("Organization not found.")
    request.organization = membership.organization  # type: ignore[attr-defined]
    request.membership = membership  # type: ignore[attr-defined]
    request.permissions = effective_permissions(membership)  # type: ignore[attr-defined]


def current_user(request: Request) -> User:
    """The authenticated user, typed (views behind IsAuthenticated only)."""
    return cast("User", request.user)


def tenant_org(request: Request) -> Organization:
    return cast("Organization", request.organization)  # type: ignore[attr-defined]


def tenant_membership(request: Request) -> Membership:
    return cast("Membership", request.membership)  # type: ignore[attr-defined]


def tenant_permissions(request: Request) -> frozenset[str]:
    return cast("frozenset[str]", getattr(request, "permissions", frozenset()))


class HasOrgPermission(BasePermission):
    """Checks ``view.required_permissions[action]`` against request.permissions."""

    message = "You do not have permission to perform this action."

    def has_permission(self, request: Request, view: Any) -> bool:
        required: dict[str, list[str]] = getattr(view, "required_permissions", {})
        action = getattr(view, "action", None) or request.method.lower()  # type: ignore[union-attr]
        if action == "metadata":  # OPTIONS
            return True
        if action not in required:
            return False  # fail closed
        codes = required[action]
        granted: frozenset[str] = getattr(request, "permissions", frozenset())
        return all(c in granted for c in codes)


class OrganizationContextMixin:
    """Resolve the tenant after authentication, before permission checks."""

    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        # DRF's initial() = perform_authentication -> check_permissions -> throttles.
        # We authenticate first, resolve the org, then let DRF continue.
        self.perform_authentication(request)  # type: ignore[attr-defined]
        if request.user and request.user.is_authenticated:
            resolve_organization(request)
        super().initial(request, *args, **kwargs)  # type: ignore[misc]


class TenantAPIView(OrganizationContextMixin, APIView):
    """Base for tenant endpoints that are not model ViewSets."""

    permission_classes = [IsAuthenticated, HasOrgPermission]
    required_permissions: dict[str, list[str]] = {}


class TenantScopedViewSet(
    OrganizationContextMixin, TenantScopedViewSetMixin, viewsets.GenericViewSet
):
    """Base class for every tenant-owned resource API.

    - get_queryset() always filters by request.organization,
    - perform_create() stamps organization + created_by,
    - serializers get ``organization`` in their context for tenant FK fields.
    """

    permission_classes = [IsAuthenticated, HasOrgPermission]
    required_permissions: dict[str, list[str]] = {}
