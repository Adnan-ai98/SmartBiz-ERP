"""Write operations for organizations. Called by views, commands and tests."""

from __future__ import annotations

import datetime as dt
from typing import TYPE_CHECKING

from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.text import slugify

from apps.core.exceptions import ValidationFailed

from .models import Membership, NumberSequence, Organization
from .signals import organization_created

if TYPE_CHECKING:
    from apps.accounts.models import User


def _unique_slug(name: str) -> str:
    base = slugify(name)[:70] or "org"
    slug, n = base, 2
    while Organization.objects.filter(slug=slug).exists():
        slug = f"{base}-{n}"
        n += 1
    return slug


@transaction.atomic
def create_organization(
    *,
    owner: User,
    name: str,
    base_currency: str,
    locale: str,
    timezone_name: str,
    fiscal_year_start_month: int,
    legal_name: str = "",
    tax_id: str = "",
    slug: str | None = None,
) -> Organization:
    """Create an organization and make ``owner`` its active owner.

    All localisation values are required arguments on purpose: there is no
    country default anywhere in the code.
    """
    org = Organization(
        name=name.strip(),
        slug=slug or _unique_slug(name),
        legal_name=legal_name,
        tax_id=tax_id,
        base_currency=base_currency.upper(),
        locale=locale,
        timezone=timezone_name,
        fiscal_year_start_month=fiscal_year_start_month,
    )
    from django.core.exceptions import ValidationError

    try:
        org.full_clean()
    except ValidationError as exc:
        raise ValidationFailed(field_errors=exc.message_dict) from exc
    org.save()
    Membership.objects.create(
        user=owner,
        organization=org,
        status=Membership.Status.ACTIVE,
        is_owner=True,
        joined_at=timezone.now(),
    )
    from apps.audit.services import record

    from .rbac import ensure_default_roles

    ensure_default_roles(org)
    record(
        organization=org,
        actor=owner,
        action="organization.created",
        entity_type="organization",
        entity_id=org.pk,
        entity_label=org.name,
        changes={"base_currency": org.base_currency, "timezone": org.timezone},
    )
    organization_created.send(sender=Organization, organization=org, owner=owner)
    return org


def next_document_number(
    *,
    organization: Organization,
    doc_type: str,
    prefix: str,
    on_date: dt.date | None = None,
    padding: int = 5,
) -> str:
    """Return the next number like ``SO-2026-00012`` and advance the sequence.

    Must run inside the caller's transaction (the one that saves the document),
    so a rollback also gives the number back. Concurrency: the sequence row is
    locked with SELECT ... FOR UPDATE, so two parallel requests queue up instead
    of reading the same value.

    The "year" is the calendar year of the business date in the organization's
    own timezone, not the server's.
    """
    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError("next_document_number must be called inside transaction.atomic()")
    year = (on_date or local_today(organization)).year

    seq = (
        NumberSequence.objects.select_for_update()
        .filter(organization=organization, doc_type=doc_type, year=year)
        .first()
    )
    if seq is None:
        # First number of the year. Two requests may race to create the row;
        # the loser hits the unique constraint, and then locks the winner's row.
        try:
            with transaction.atomic():
                NumberSequence.objects.create(
                    organization=organization, doc_type=doc_type, year=year
                )
        except IntegrityError:
            pass
        seq = NumberSequence.objects.select_for_update().get(
            organization=organization, doc_type=doc_type, year=year
        )
    value = seq.next_value
    seq.next_value = value + 1
    seq.save(update_fields=["next_value"])
    return f"{prefix}-{year}-{value:0{padding}d}"


def next_code(*, organization: Organization, doc_type: str, prefix: str, padding: int = 5) -> str:
    """Year-less master-data code such as ``CUST-00042`` (customers, suppliers...)."""
    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError("next_code must be called inside transaction.atomic()")
    try:
        with transaction.atomic():
            NumberSequence.objects.get_or_create(
                organization=organization, doc_type=doc_type, year=0
            )
    except IntegrityError:
        pass
    seq = NumberSequence.objects.select_for_update().get(
        organization=organization, doc_type=doc_type, year=0
    )
    value = seq.next_value
    seq.next_value = value + 1
    seq.save(update_fields=["next_value"])
    return f"{prefix}-{value:0{padding}d}"


def local_today(organization: Organization) -> dt.date:
    """Today's date in the organization's timezone (business dates use this)."""
    import zoneinfo

    return timezone.now().astimezone(zoneinfo.ZoneInfo(organization.timezone)).date()
