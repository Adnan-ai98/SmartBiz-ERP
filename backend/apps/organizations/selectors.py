"""Read queries for organizations."""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db.models import QuerySet

from .models import Membership, Organization

if TYPE_CHECKING:
    from apps.accounts.models import User


def active_memberships_for_user(*, user: User) -> QuerySet[Membership]:
    return (
        Membership.objects.filter(
            user=user,
            status=Membership.Status.ACTIVE,
            organization__status=Organization.Status.ACTIVE,
        )
        .select_related("organization")
        .order_by("organization__name")
    )


def get_active_membership(*, user: User, organization_id: str) -> Membership | None:
    return active_memberships_for_user(user=user).filter(organization_id=organization_id).first()


def users_with_permission(*, organization: Organization, code: str) -> list[dict[str, str]]:
    """Active members who hold ``code`` (owners hold every code). Used for
    notification payloads, e.g. the approvers of a purchase request."""
    from django.db.models import Q

    qs = (
        Membership.objects.filter(organization=organization, status=Membership.Status.ACTIVE)
        .filter(Q(is_owner=True) | Q(roles__permissions__code=code))
        .select_related("user")
        .distinct()
    )
    return [{"id": str(m.user_id), "name": m.user.full_name, "email": m.user.email} for m in qs]
