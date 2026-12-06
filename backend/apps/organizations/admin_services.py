"""
Administration services: registration, organization settings, members,
invitations and roles. Every change writes an audit row in the same
transaction, and every role change bumps the organization's permission-cache
version so new permissions apply on the very next request.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import secrets
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.dispatch import Signal
from django.utils import timezone

from apps.accounts.models import User
from apps.accounts.services import check_password_strength
from apps.audit.services import diff, record
from apps.core.exceptions import BusinessRuleViolation, NotFound, ValidationFailed

from .models import Invitation, Membership, Organization, Role
from .permissions import all_codes
from .rbac import bump_permissions_version
from .services import create_organization

if TYPE_CHECKING:
    from .models import Permission

INVITATION_TTL = dt.timedelta(days=7)

# Sent before the base currency changes. Finance (Phase 3) connects a receiver
# that raises BusinessRuleViolation once journal entries exist, because
# changing the currency of an existing ledger would corrupt every amount.
base_currency_changing = Signal()  # kwargs: organization, new_currency


# --------------------------------------------------------------------------
# Registration
# --------------------------------------------------------------------------
@transaction.atomic
def register(
    *,
    email: str,
    password: str,
    full_name: str,
    organization_name: str,
    base_currency: str,
    locale: str,
    timezone_name: str,
    fiscal_year_start_month: int,
) -> tuple[User, Organization]:
    email = email.strip().lower()
    if User.objects.filter(email__iexact=email).exists():
        raise ValidationFailed(
            field_errors={"email": ["An account with this email already exists. Sign in instead."]}
        )
    probe = User(email=email, full_name=full_name)
    check_password_strength(password, probe)
    user = User.objects.create_user(email, password, full_name=full_name.strip())
    org = create_organization(
        owner=user,
        name=organization_name,
        base_currency=base_currency,
        locale=locale,
        timezone_name=timezone_name,
        fiscal_year_start_month=fiscal_year_start_month,
    )
    return user, org


# --------------------------------------------------------------------------
# Organization settings
# --------------------------------------------------------------------------
ORG_EDITABLE_FIELDS = (
    "name",
    "legal_name",
    "tax_id",
    "base_currency",
    "locale",
    "timezone",
    "fiscal_year_start_month",
    "allow_negative_stock",
    "price_variance_tolerance_percent",
    "email",
    "phone",
    "address_line1",
    "address_line2",
    "city",
    "region",
    "postal_code",
    "country",
    "document_prefixes",
)


@transaction.atomic
def update_organization(
    *, organization: Organization, actor: User, data: dict[str, Any]
) -> Organization:
    org = Organization.objects.select_for_update().get(pk=organization.pk)
    before = {f: getattr(org, f) for f in ORG_EDITABLE_FIELDS}
    for field, value in data.items():
        if field not in ORG_EDITABLE_FIELDS:
            continue
        if field == "base_currency":
            value = str(value).upper()
            if value != org.base_currency:
                base_currency_changing.send(
                    sender=Organization, organization=org, new_currency=value
                )
        if field == "country":
            value = str(value).upper()
        setattr(org, field, value)
    try:
        org.full_clean(exclude=["slug"])
    except ValidationError as exc:
        raise ValidationFailed(field_errors=exc.message_dict) from exc
    org.save()
    after = {f: getattr(org, f) for f in ORG_EDITABLE_FIELDS}
    changes = diff(before, after)
    if changes:
        record(
            organization=org,
            actor=actor,
            action="organization.updated",
            entity_type="organization",
            entity_id=org.pk,
            entity_label=org.name,
            changes=changes,
        )
    return org


# --------------------------------------------------------------------------
# Roles
# --------------------------------------------------------------------------
def _permissions_from_codes(codes: Iterable[str]) -> list[Permission]:
    from .models import Permission

    codes = set(codes)
    unknown = codes - set(all_codes())
    if unknown:
        raise ValidationFailed(
            field_errors={"permissions": [f"Unknown permission: {c}" for c in sorted(unknown)]}
        )
    return list(Permission.objects.filter(code__in=codes))


def _get_role(organization: Organization, role_id: Any, *, for_update: bool = False) -> Role:
    qs = Role.objects.filter(organization=organization)
    if for_update:
        qs = qs.select_for_update()
    role = qs.filter(pk=role_id).first()
    if role is None:
        raise NotFound("Role not found.")
    return role


@transaction.atomic
def create_role(
    *,
    organization: Organization,
    actor: User,
    name: str,
    description: str = "",
    permission_codes: Iterable[str],
) -> Role:
    perms = _permissions_from_codes(permission_codes)
    try:
        with transaction.atomic():
            role = Role.objects.create(
                organization=organization, name=name.strip(), description=description
            )
    except IntegrityError as exc:
        raise ValidationFailed(
            field_errors={"name": ["A role with this name already exists."]}
        ) from exc
    role.permissions.set(perms)
    record(
        organization=organization,
        actor=actor,
        action="role.created",
        entity_type="role",
        entity_id=role.pk,
        entity_label=role.name,
        changes={"permissions": sorted(p.code for p in perms)},
    )
    return role


@transaction.atomic
def update_role(
    *, organization: Organization, actor: User, role_id: Any, data: dict[str, Any]
) -> Role:
    role = _get_role(organization, role_id, for_update=True)
    if role.is_system:
        raise BusinessRuleViolation(
            "Built-in roles are managed by the system. Create a custom role instead.",
            code="system_role_read_only",
        )
    before = {
        "name": role.name,
        "description": role.description,
        "permissions": sorted(role.permissions.values_list("code", flat=True)),
    }
    if "name" in data:
        role.name = data["name"].strip()
    if "description" in data:
        role.description = data["description"]
    try:
        with transaction.atomic():
            role.save()
    except IntegrityError as exc:
        raise ValidationFailed(
            field_errors={"name": ["A role with this name already exists."]}
        ) from exc
    if "permission_codes" in data:
        role.permissions.set(_permissions_from_codes(data["permission_codes"]))
        bump_permissions_version(organization)
    after = {
        "name": role.name,
        "description": role.description,
        "permissions": sorted(role.permissions.values_list("code", flat=True)),
    }
    record(
        organization=organization,
        actor=actor,
        action="role.updated",
        entity_type="role",
        entity_id=role.pk,
        entity_label=role.name,
        changes=diff(before, after),
    )
    return role


@transaction.atomic
def delete_role(*, organization: Organization, actor: User, role_id: Any) -> None:
    role = _get_role(organization, role_id, for_update=True)
    if role.is_system:
        raise BusinessRuleViolation(
            "Built-in roles cannot be deleted.", code="system_role_read_only"
        )
    in_use = Membership.objects.filter(roles=role).count()
    if in_use:
        raise BusinessRuleViolation(
            f"This role is assigned to {in_use} member(s). Remove it from them first.",
            code="role_in_use",
            details={"members": in_use},
        )
    record(
        organization=organization,
        actor=actor,
        action="role.deleted",
        entity_type="role",
        entity_id=role.pk,
        entity_label=role.name,
    )
    role.delete()
    bump_permissions_version(organization)


# --------------------------------------------------------------------------
# Members
# --------------------------------------------------------------------------
def _get_membership(organization: Organization, membership_id: Any) -> Membership:
    m = (
        Membership.objects.select_for_update()
        .filter(organization=organization, pk=membership_id)
        .select_related("user")
        .first()
    )
    if m is None:
        raise NotFound("Member not found.")
    return m


def _roles_in_org(organization: Organization, role_ids: Iterable[Any]) -> list[Role]:
    ids = {str(r) for r in role_ids}
    roles = list(Role.objects.filter(organization=organization, pk__in=ids))
    if len(roles) != len(ids):
        raise ValidationFailed(field_errors={"role_ids": ["One or more roles do not exist."]})
    return roles


@transaction.atomic
def set_member_roles(
    *, organization: Organization, actor: User, membership_id: Any, role_ids: Iterable[Any]
) -> Membership:
    m = _get_membership(organization, membership_id)
    roles = _roles_in_org(organization, role_ids)
    before = sorted(m.roles.values_list("name", flat=True))
    m.roles.set(roles)
    bump_permissions_version(organization)
    record(
        organization=organization,
        actor=actor,
        action="member.roles_changed",
        entity_type="membership",
        entity_id=m.pk,
        entity_label=m.user.email,
        changes={"roles": {"from": before, "to": sorted(r.name for r in roles)}},
    )
    return m


@transaction.atomic
def deactivate_member(*, organization: Organization, actor: User, membership_id: Any) -> Membership:
    m = _get_membership(organization, membership_id)
    if m.is_owner:
        raise BusinessRuleViolation(
            "The organization owner cannot be deactivated.", code="owner_protected"
        )
    if m.user_id == actor.pk:
        raise BusinessRuleViolation("You cannot deactivate yourself.", code="self_deactivation")
    if m.status != Membership.Status.ACTIVE:
        raise BusinessRuleViolation("This member is not active.", code="invalid_state_transition")
    m.status = Membership.Status.DEACTIVATED
    m.save(update_fields=["status", "updated_at"])
    bump_permissions_version(organization)
    record(
        organization=organization,
        actor=actor,
        action="member.deactivated",
        entity_type="membership",
        entity_id=m.pk,
        entity_label=m.user.email,
        changes={"status": {"from": "active", "to": "deactivated"}},
    )
    return m


@transaction.atomic
def reactivate_member(*, organization: Organization, actor: User, membership_id: Any) -> Membership:
    m = _get_membership(organization, membership_id)
    if m.status != Membership.Status.DEACTIVATED:
        raise BusinessRuleViolation(
            "Only deactivated members can be reactivated.", code="invalid_state_transition"
        )
    m.status = Membership.Status.ACTIVE
    m.save(update_fields=["status", "updated_at"])
    bump_permissions_version(organization)
    record(
        organization=organization,
        actor=actor,
        action="member.reactivated",
        entity_type="membership",
        entity_id=m.pk,
        entity_label=m.user.email,
        changes={"status": {"from": "deactivated", "to": "active"}},
    )
    return m


# --------------------------------------------------------------------------
# Invitations
# --------------------------------------------------------------------------
def _hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


@transaction.atomic
def invite_member(
    *, organization: Organization, actor: User, email: str, role_ids: Iterable[Any]
) -> tuple[Invitation, str]:
    email = email.strip().lower()
    if Membership.objects.filter(
        organization=organization, user__email__iexact=email, status=Membership.Status.ACTIVE
    ).exists():
        raise BusinessRuleViolation("This person is already a member.", code="already_member")
    roles = _roles_in_org(organization, role_ids)
    # Replace an older open invitation for the same email (resend).
    Invitation.objects.filter(
        organization=organization,
        email__iexact=email,
        accepted_at__isnull=True,
        revoked_at__isnull=True,
    ).update(revoked_at=timezone.now())
    raw = secrets.token_urlsafe(32)
    inv = Invitation.objects.create(
        organization=organization,
        email=email,
        token_hash=_hash_token(raw),
        invited_by=actor,
        expires_at=timezone.now() + INVITATION_TTL,
    )
    inv.roles.set(roles)
    record(
        organization=organization,
        actor=actor,
        action="invitation.created",
        entity_type="invitation",
        entity_id=inv.pk,
        entity_label=email,
        changes={"roles": sorted(r.name for r in roles)},
    )
    link = f"{settings.FRONTEND_URL}/accept-invite?token={raw}"
    transaction.on_commit(
        lambda: send_mail(
            subject=f"You're invited to {organization.name} on SmartBiz ERP",
            message=(
                f"{actor.get_full_name()} invited you to join {organization.name}.\n\n"
                f"Accept the invitation (valid for 7 days, single use):\n{link}\n"
            ),
            from_email=None,
            recipient_list=[email],
        )
    )
    return inv, raw


@transaction.atomic
def revoke_invitation(*, organization: Organization, actor: User, invitation_id: Any) -> Invitation:
    inv = (
        Invitation.objects.select_for_update()
        .filter(organization=organization, pk=invitation_id)
        .first()
    )
    if inv is None:
        raise NotFound("Invitation not found.")
    if inv.status != "pending":
        raise BusinessRuleViolation(
            f"This invitation is already {inv.status}.", code="invalid_state_transition"
        )
    inv.revoked_at = timezone.now()
    inv.save(update_fields=["revoked_at"])
    record(
        organization=organization,
        actor=actor,
        action="invitation.revoked",
        entity_type="invitation",
        entity_id=inv.pk,
        entity_label=inv.email,
    )
    return inv


class InvalidInvitation(BusinessRuleViolation):
    status_code = 400
    code = "invalid_invitation"
    default_message = "This invitation link is invalid, expired or already used."


def lookup_invitation(*, token: str) -> Invitation:
    inv = (
        Invitation.objects.select_related("organization", "invited_by")
        .filter(token_hash=_hash_token(token))
        .first()
    )
    if inv is None or inv.status != "pending":
        raise InvalidInvitation()
    return inv


@transaction.atomic
def accept_invitation(
    *, token: str, user: User | None, full_name: str = "", password: str = ""
) -> tuple[User, Membership]:
    """Accept an invitation.

    - Signed in: the signed-in email must match the invited email.
    - Not signed in: creates the account (if none exists for that email).
    Single use: the invitation row is locked, then marked accepted.
    """
    inv = (
        Invitation.objects.select_for_update()
        .filter(token_hash=_hash_token(token))
        .select_related("organization")
        .first()
    )
    if inv is None or inv.status != "pending":
        raise InvalidInvitation()
    if user is not None and user.is_authenticated:
        if user.email.lower() != inv.email.lower():
            raise BusinessRuleViolation(
                f"This invitation is for {inv.email}. Sign in with that account to accept it.",
                code="invitation_email_mismatch",
            )
    else:
        if User.objects.filter(email__iexact=inv.email).exists():
            raise BusinessRuleViolation(
                "An account with this email exists. Sign in to accept.", code="login_required"
            )
        check_password_strength(password, User(email=inv.email, full_name=full_name))
        user = User.objects.create_user(inv.email, password, full_name=full_name.strip())

    m, created = Membership.objects.select_for_update().get_or_create(
        user=user,
        organization=inv.organization,
        defaults={"status": Membership.Status.ACTIVE, "joined_at": timezone.now()},
    )
    if not created:
        if m.status == Membership.Status.ACTIVE:
            raise BusinessRuleViolation("You are already a member.", code="already_member")
        m.status = Membership.Status.ACTIVE
        m.joined_at = timezone.now()
        m.save(update_fields=["status", "joined_at", "updated_at"])
    m.roles.set(inv.roles.all())
    inv.accepted_at = timezone.now()
    inv.accepted_by = user
    inv.save(update_fields=["accepted_at", "accepted_by"])
    bump_permissions_version(inv.organization)
    record(
        organization=inv.organization,
        actor=user,
        action="invitation.accepted",
        entity_type="membership",
        entity_id=m.pk,
        entity_label=user.email,
    )
    return user, m
