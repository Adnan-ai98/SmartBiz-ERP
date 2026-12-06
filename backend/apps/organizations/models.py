"""
Organization (the tenant), Membership (user <-> organization) and
NumberSequence (gap-free document numbers per organization).

Phase 1 keeps Membership minimal (user, organization, status, is_owner).
Roles and permissions are attached in Phase 2 by an additive migration.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from django.conf import settings
from django.db import models

from apps.core.ids import new_uuid
from apps.core.validators import (
    validate_currency_code,
    validate_locale,
    validate_month,
    validate_timezone,
)


def _choices_check(
    field: str, choices: type[models.TextChoices], name: str
) -> models.CheckConstraint:
    """DB-level CHECK so a status can never hold a value the code doesn't know."""
    return models.CheckConstraint(condition=models.Q(**{f"{field}__in": choices.values}), name=name)


class OrganizationStatus(models.TextChoices):
    ACTIVE = "active", "Active"
    SUSPENDED = "suspended", "Suspended"


class MembershipStatus(models.TextChoices):
    INVITED = "invited", "Invited"
    ACTIVE = "active", "Active"
    DEACTIVATED = "deactivated", "Deactivated"


class Organization(models.Model):
    """A tenant. Every business row in the system belongs to exactly one.

    Localisation is per organization and has no defaults in code: currency,
    locale, timezone and fiscal year start are chosen when the organization is
    created (decision D7 + the "general-purpose platform" rule).
    """

    Status = OrganizationStatus

    id = models.UUIDField(primary_key=True, default=new_uuid, editable=False)
    name = models.CharField(max_length=255)
    slug = models.SlugField(max_length=80, unique=True)
    legal_name = models.CharField(max_length=255, blank=True)
    tax_id = models.CharField(max_length=100, blank=True)
    base_currency = models.CharField(max_length=3, validators=[validate_currency_code])
    locale = models.CharField(max_length=35, validators=[validate_locale])
    timezone = models.CharField(max_length=64, validators=[validate_timezone])
    fiscal_year_start_month = models.PositiveSmallIntegerField(validators=[validate_month])
    allow_negative_stock = models.BooleanField(default=False)
    # D11: supplier-bill price variances above this (absolute %, vs receipt cost) need approval.
    price_variance_tolerance_percent = models.DecimalField(
        max_digits=7, decimal_places=4, default=Decimal("5")
    )
    # Contact / address (ADM-08). Country is an optional ISO 3166-1 alpha-2 code.
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=50, blank=True)
    address_line1 = models.CharField(max_length=255, blank=True)
    address_line2 = models.CharField(max_length=255, blank=True)
    city = models.CharField(max_length=100, blank=True)
    region = models.CharField(max_length=100, blank=True)
    postal_code = models.CharField(max_length=20, blank=True)
    country = models.CharField(max_length=2, blank=True)
    # Per-document-type number prefixes, e.g. {"sales_order": "SO"}. Missing
    # keys fall back to each module's built-in prefix.
    document_prefixes = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            _choices_check("status", OrganizationStatus, "org_status_valid"),
            models.CheckConstraint(
                condition=models.Q(fiscal_year_start_month__gte=1, fiscal_year_start_month__lte=12),
                name="org_fy_month_1_12",
            ),
            models.CheckConstraint(
                condition=models.Q(base_currency__regex=r"^[A-Z]{3}$"), name="org_currency_iso"
            ),
            models.CheckConstraint(
                condition=models.Q(
                    price_variance_tolerance_percent__gte=0,
                    price_variance_tolerance_percent__lte=100,
                ),
                name="org_variance_tolerance_0_100",
            ),
        ]

    def __str__(self) -> str:
        return self.name

    @property
    def is_active(self) -> bool:
        return self.status == self.Status.ACTIVE


class Membership(models.Model):
    """Links a user to an organization (decision D2: one user, many orgs)."""

    Status = MembershipStatus

    id = models.UUIDField(primary_key=True, default=new_uuid, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="memberships"
    )
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="memberships"
    )
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE)
    is_owner = models.BooleanField(default=False)
    roles: models.ManyToManyField[Role, Any] = models.ManyToManyField(
        "Role", blank=True, related_name="memberships"
    )
    joined_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["organization__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "organization"], name="membership_user_org_uniq"
            ),
            _choices_check("status", MembershipStatus, "membership_status_valid"),
        ]
        indexes = [models.Index(fields=["organization", "status"])]

    def __str__(self) -> str:
        return f"{self.user} @ {self.organization}"

    @property
    def is_active(self) -> bool:
        return self.status == self.Status.ACTIVE


class NumberSequence(models.Model):
    """Next document number per (organization, document type, year).

    Rows are locked with SELECT ... FOR UPDATE while a number is taken, inside
    the same transaction that saves the document. If that transaction rolls
    back, the increment rolls back too, so numbers stay gap-free.
    """

    id = models.UUIDField(primary_key=True, default=new_uuid, editable=False)
    organization = models.ForeignKey(
        Organization, on_delete=models.RESTRICT, related_name="number_sequences"
    )
    doc_type = models.CharField(max_length=50)
    year = models.PositiveSmallIntegerField()
    next_value = models.PositiveIntegerField(default=1)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "doc_type", "year"], name="numberseq_org_type_year_uniq"
            ),
            models.CheckConstraint(
                condition=models.Q(next_value__gte=1), name="numberseq_next_ge_1"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.organization_id}:{self.doc_type}:{self.year} -> {self.next_value}"


class Permission(models.Model):
    """A global permission code such as ``sales.confirm_order``.

    Codes are declared in each app's ``permissions.py`` and copied to this
    table by ``sync_permissions`` (it also runs after every ``migrate``).
    """

    id = models.UUIDField(primary_key=True, default=new_uuid, editable=False)
    code = models.CharField(max_length=100, unique=True)
    module = models.CharField(max_length=50)
    description = models.CharField(max_length=255)

    class Meta:
        ordering = ["module", "code"]

    def __str__(self) -> str:
        return self.code


class Role(models.Model):
    """A named bundle of permissions inside one organization.

    System roles are seeded for every organization and kept in sync with the
    code (read-only in the UI). Custom roles are created by admins.
    """

    id = models.UUIDField(primary_key=True, default=new_uuid, editable=False)
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="roles")
    name = models.CharField(max_length=100)
    description = models.CharField(max_length=255, blank=True)
    is_system = models.BooleanField(default=False)
    system_key = models.CharField(max_length=50, blank=True)
    permissions = models.ManyToManyField(Permission, blank=True, related_name="roles")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-is_system", "name"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "name"], name="role_org_name_uniq"),
            models.UniqueConstraint(
                fields=["organization", "system_key"],
                condition=~models.Q(system_key=""),
                name="role_org_system_key_uniq",
            ),
        ]

    def __str__(self) -> str:
        return self.name


class Invitation(models.Model):
    """Single-use, expiring invitation to join an organization (ADM-04).

    Only a SHA-256 hash of the token is stored; the raw token exists only in
    the email link, so a database leak does not expose usable invitations.
    """

    id = models.UUIDField(primary_key=True, default=new_uuid, editable=False)
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="invitations"
    )
    email = models.EmailField()
    token_hash = models.CharField(max_length=64, unique=True)
    roles = models.ManyToManyField(Role, blank=True, related_name="+")
    invited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    expires_at = models.DateTimeField()
    accepted_at = models.DateTimeField(null=True, blank=True)
    accepted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    revoked_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["organization", "email"])]
        constraints = [
            # At most one open (not accepted, not revoked) invitation per email per org.
            models.UniqueConstraint(
                fields=["organization", "email"],
                condition=models.Q(accepted_at__isnull=True, revoked_at__isnull=True),
                name="invitation_one_open_per_email",
            )
        ]

    def __str__(self) -> str:
        return f"{self.email} -> {self.organization_id}"

    @property
    def status(self) -> str:
        from django.utils import timezone

        if self.accepted_at:
            return "accepted"
        if self.revoked_at:
            return "revoked"
        if self.expires_at <= timezone.now():
            return "expired"
        return "pending"
