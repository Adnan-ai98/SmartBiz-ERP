"""
Ledger services: seeding, periods, posting, reversing.

``post_journal_entry`` is the ONE function every module uses to touch the
ledger (inventory adjustments, deliveries, invoices, payroll...). It checks the
rules, numbers the entry, writes it and the audit row, all in the caller's
transaction.
"""

from __future__ import annotations

import calendar
import datetime as dt
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.audit.services import record
from apps.core.exceptions import BusinessRuleViolation, NotFound, ValidationFailed
from apps.core.money import ZERO, quantize_money, to_decimal
from apps.organizations.services import next_document_number

from .defaults import DEFAULT_ACCOUNTS, DEFAULT_JOURNALS, DEFAULT_PAYMENT_METHODS
from .models import (
    POSTING_ROLES,
    Account,
    AccountingPeriod,
    EntryStatus,
    FiscalYear,
    Journal,
    JournalEntry,
    JournalLine,
    PaymentMethod,
    PeriodStatus,
    PostingConfig,
    TaxRate,
)

if TYPE_CHECKING:
    from apps.accounts.models import User
    from apps.organizations.models import Organization


# --------------------------------------------------------------- errors
class UnbalancedEntry(BusinessRuleViolation):
    code = "unbalanced_entry"
    default_message = "Total debits must equal total credits."


class PeriodClosed(BusinessRuleViolation):
    code = "period_closed"
    default_message = "The accounting period for this date is closed."


class AlreadyPosted(BusinessRuleViolation):
    code = "already_posted"
    default_message = "This document has already been posted to the ledger."


class EntryImmutable(BusinessRuleViolation):
    code = "entry_immutable"
    default_message = "Posted journal entries cannot be changed. Reverse it instead."


# --------------------------------------------------------------- seeding
@transaction.atomic
def seed_organization_finance(organization: Organization) -> None:
    """Idempotent: creates whatever default finance setup is missing."""
    by_code = {a.code: a for a in Account.objects.filter(organization=organization)}
    roles: dict[str, str] = {}
    for code, name, typ, subtype, role in DEFAULT_ACCOUNTS:
        acc = by_code.get(code)
        if acc is None:
            acc = Account.objects.create(
                organization=organization, code=code, name=name, account_type=typ, subtype=subtype
            )
        if role:
            roles[role] = str(acc.pk)
    for code, name in DEFAULT_JOURNALS:
        Journal.objects.get_or_create(organization=organization, code=code, defaults={"name": name})
    cfg, created = PostingConfig.objects.get_or_create(
        organization=organization, defaults={"accounts": roles}
    )
    if not created:
        cfg.accounts = {**roles, **cfg.accounts}  # keep the org's own choices
        cfg.save(update_fields=["accounts", "updated_at"])
    TaxRate.objects.get_or_create(
        organization=organization,
        name="No tax (0%)",
        defaults={
            "rate": Decimal("0"),
            "sales_tax_account_id": roles.get("output_tax"),
            "purchase_tax_account_id": roles.get("input_tax"),
        },
    )
    for name, category, role in DEFAULT_PAYMENT_METHODS:
        PaymentMethod.objects.get_or_create(
            organization=organization,
            name=name,
            defaults={"category": category, "default_account_id": roles[role]},
        )
    ensure_fiscal_year(organization, _today(organization))


def _today(organization: Organization) -> dt.date:
    from apps.organizations.services import local_today

    return local_today(organization)


# --------------------------------------------------------------- posting config
def posting_account(organization: Organization, role: str) -> Account:
    if role not in POSTING_ROLES:
        raise ValueError(f"Unknown posting role {role!r}")
    cfg = PostingConfig.objects.filter(organization=organization).first()
    acc_id = cfg.accounts.get(role) if cfg else None
    acc = (
        Account.objects.filter(
            organization=organization, pk=acc_id, is_active=True, is_postable=True
        ).first()
        if acc_id
        else None
    )
    if acc is None:
        raise BusinessRuleViolation(
            f"No active ledger account is configured for '{role}'. Set it in Finance > Posting settings.",
            code="posting_account_missing",
            details={"role": role},
        )
    return acc


@transaction.atomic
def update_posting_config(
    *, organization: Organization, actor: User, accounts: dict[str, str]
) -> PostingConfig:
    cfg = PostingConfig.objects.select_for_update().get(organization=organization)
    errors: dict[str, list[str]] = {}
    for role, acc_id in accounts.items():
        if role not in POSTING_ROLES:
            errors[role] = ["Unknown posting role."]
        elif not Account.objects.filter(
            organization=organization, pk=acc_id, is_postable=True, is_active=True
        ).exists():
            errors[role] = ["Choose an active, postable account of this organization."]
    if errors:
        raise ValidationFailed(field_errors=errors)
    before = dict(cfg.accounts)
    cfg.accounts = {**cfg.accounts, **{k: str(v) for k, v in accounts.items()}}
    cfg.save(update_fields=["accounts", "updated_at"])
    from apps.audit.services import diff

    record(
        organization=organization,
        actor=actor,
        action="finance.posting_config_updated",
        entity_type="posting_config",
        entity_id=None,
        changes=diff(before, cfg.accounts),
    )
    return cfg


# --------------------------------------------------------------- periods
def _add_months(d: dt.date, months: int) -> dt.date:
    m = d.month - 1 + months
    y = d.year + m // 12
    m = m % 12 + 1
    return dt.date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def fiscal_year_bounds(organization: Organization, on: dt.date) -> tuple[dt.date, dt.date]:
    start_month = organization.fiscal_year_start_month
    year = on.year if on.month >= start_month else on.year - 1
    start = dt.date(year, start_month, 1)
    end = _add_months(start, 12) - dt.timedelta(days=1)
    return start, end


def ensure_fiscal_year(organization: Organization, on: dt.date) -> FiscalYear:
    """Return the fiscal year containing ``on``, creating it (and 12 monthly periods) if needed."""
    start, end = fiscal_year_bounds(organization, on)
    fy = FiscalYear.objects.filter(organization=organization, start_date=start).first()
    if fy:
        return fy
    name = f"FY {start.year}" if start.month == 1 else f"FY {start.year}-{str(end.year)[-2:]}"
    try:
        with transaction.atomic():
            fy = FiscalYear.objects.create(
                organization=organization, name=name, start_date=start, end_date=end
            )
            for i in range(12):
                p_start = _add_months(start, i)
                p_end = _add_months(start, i + 1) - dt.timedelta(days=1)
                AccountingPeriod.objects.create(
                    organization=organization,
                    fiscal_year=fy,
                    start_date=p_start,
                    end_date=p_end,
                    name=p_start.strftime("%b %Y"),
                )
    except IntegrityError:  # created concurrently
        fy = FiscalYear.objects.get(organization=organization, start_date=start)
    return fy


def open_period_for(organization: Organization, on: dt.date) -> AccountingPeriod:
    ensure_fiscal_year(organization, on)
    period = (
        AccountingPeriod.objects.select_for_update(of=("self",))
        .filter(organization=organization, start_date__lte=on, end_date__gte=on)
        .first()
    )
    if period is None:  # pragma: no cover - ensure_fiscal_year always creates one
        raise PeriodClosed("No accounting period covers this date.")
    if period.status != PeriodStatus.OPEN:
        raise PeriodClosed(details={"period": period.name, "date": on.isoformat()})
    return period


@transaction.atomic
def set_period_status(
    *, organization: Organization, actor: User, period_id: Any, status: str
) -> AccountingPeriod:
    period = (
        AccountingPeriod.objects.select_for_update()
        .filter(organization=organization, pk=period_id)
        .first()
    )
    if period is None:
        raise NotFound("Period not found.")
    if period.status == status:
        raise BusinessRuleViolation(f"Period is already {status}.", code="invalid_state_transition")
    period.status = status
    period.updated_by = actor
    period.save(update_fields=["status", "updated_by", "updated_at"])
    record(
        organization=organization,
        actor=actor,
        action=f"finance.period_{'closed' if status == 'closed' else 'reopened'}",
        entity_type="period",
        entity_id=period.pk,
        entity_label=period.name,
        changes={"status": {"from": "open" if status == "closed" else "closed", "to": status}},
    )
    return period


# --------------------------------------------------------------- posting
@dataclass(frozen=True)
class LineSpec:
    account: Account
    debit: Decimal = ZERO
    credit: Decimal = ZERO
    description: str = ""
    partner_type: str = ""
    partner_id: Any = None


def debit(account: Account, amount: Decimal | str, description: str = "", **kw: Any) -> LineSpec:
    return LineSpec(account=account, debit=quantize_money(amount), description=description, **kw)


def credit(account: Account, amount: Decimal | str, description: str = "", **kw: Any) -> LineSpec:
    return LineSpec(account=account, credit=quantize_money(amount), description=description, **kw)


def _normalise(lines: Iterable[LineSpec]) -> list[LineSpec]:
    """Drop zero lines; turn negative amounts into the opposite side."""
    out: list[LineSpec] = []
    for ln in lines:
        d, c = quantize_money(ln.debit), quantize_money(ln.credit)
        if d < 0:
            d, c = ZERO, c - d
        if c < 0:
            d, c = d - c, ZERO
        if d and c:  # both sides on one line: net them
            d, c = (d - c, ZERO) if d > c else (ZERO, c - d)
        if d == 0 and c == 0:
            continue
        out.append(LineSpec(ln.account, d, c, ln.description, ln.partner_type, ln.partner_id))
    return out


def _validate_lines(organization: Organization, lines: Sequence[LineSpec]) -> None:
    if len(lines) < 2:
        raise UnbalancedEntry("A journal entry needs at least two non-zero lines.")
    total_d = sum((ln.debit for ln in lines), ZERO)
    total_c = sum((ln.credit for ln in lines), ZERO)
    if total_d != total_c:
        raise UnbalancedEntry(details={"debit": str(total_d), "credit": str(total_c)})
    for ln in lines:
        acc = ln.account
        if acc.organization_id != organization.pk:
            raise NotFound("Account not found.")
        if not acc.is_postable or not acc.is_active:
            raise BusinessRuleViolation(
                f"Account {acc.code} cannot be posted to.", code="account_not_postable"
            )


def _assign_number(organization: Organization, entry: JournalEntry) -> str:
    return next_document_number(
        organization=organization,
        doc_type=f"journal:{entry.journal.code}",
        prefix=entry.journal.code,
        on_date=entry.entry_date,
    )


def _finalise_posting(
    organization: Organization, actor: User | None, entry: JournalEntry
) -> JournalEntry:
    entry.period = open_period_for(organization, entry.entry_date)
    entry.number = _assign_number(organization, entry)
    entry.status = EntryStatus.POSTED
    entry.posted_at = timezone.now()
    entry.posted_by = actor
    entry.updated_by = actor
    entry.save(
        update_fields=[
            "period",
            "number",
            "status",
            "posted_at",
            "posted_by",
            "updated_by",
            "updated_at",
        ]
    )
    record(
        organization=organization,
        actor=actor,
        action="finance.entry_posted",
        entity_type="journal_entry",
        entity_id=entry.pk,
        entity_label=entry.number,
        changes={
            "source": f"{entry.source_type}:{entry.source_id}" if entry.source_id else "manual",
            "total": str(sum((ln.debit for ln in entry.lines.all()), ZERO)),
        },
    )
    return entry


def post_journal_entry(
    *,
    organization: Organization,
    actor: User | None,
    journal_code: str,
    entry_date: dt.date,
    lines: Iterable[LineSpec],
    memo: str = "",
    source_type: str = "",
    source_id: Any = None,
) -> JournalEntry:
    """Validate and post a balanced entry. Must run inside the caller's transaction."""
    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError("post_journal_entry must be called inside transaction.atomic()")
    norm = _normalise(lines)
    _validate_lines(organization, norm)
    journal = Journal.objects.filter(organization=organization, code=journal_code).first()
    if journal is None:
        raise BusinessRuleViolation(
            f"Journal {journal_code} does not exist.", code="journal_missing"
        )
    try:
        with transaction.atomic():
            entry = JournalEntry.objects.create(
                organization=organization,
                journal=journal,
                entry_date=entry_date,
                memo=memo[:255],
                source_type=source_type,
                source_id=getattr(source_id, "pk", source_id),
                created_by=actor,
                updated_by=actor,
            )
    except IntegrityError as exc:
        if "je_one_entry_per_source" in str(exc):
            raise AlreadyPosted(
                details={"source_type": source_type, "source_id": str(source_id)}
            ) from exc
        raise
    JournalLine.objects.bulk_create(
        [
            JournalLine(
                organization=organization,
                entry=entry,
                line_no=i,
                account=ln.account,
                debit=ln.debit,
                credit=ln.credit,
                description=ln.description[:255],
                partner_type=ln.partner_type,
                partner_id=ln.partner_id,
                created_by=actor,
                updated_by=actor,
            )
            for i, ln in enumerate(norm, start=1)
        ]
    )
    return _finalise_posting(organization, actor, entry)


# --------------------------------------------------------------- manual entries
def _lines_from_payload(
    organization: Organization, payload: list[dict[str, Any]]
) -> list[LineSpec]:
    ids = {str(p["account"]) for p in payload}
    accounts = {str(a.pk): a for a in Account.objects.filter(organization=organization, pk__in=ids)}
    out = []
    for i, p in enumerate(payload):
        acc = accounts.get(str(p["account"]))
        if acc is None:
            raise ValidationFailed(field_errors={f"lines[{i}].account": ["Account not found."]})
        out.append(
            LineSpec(
                acc,
                to_decimal(p.get("debit") or "0"),
                to_decimal(p.get("credit") or "0"),
                p.get("description", ""),
            )
        )
    return out


@transaction.atomic
def save_draft_entry(
    *, organization: Organization, actor: User, data: dict[str, Any], entry_id: Any = None
) -> JournalEntry:
    """Create or replace a draft manual entry (balance is checked only when posting)."""
    lines = _normalise(_lines_from_payload(organization, data.get("lines", [])))
    for ln in lines:
        if ln.account.organization_id != organization.pk:  # pragma: no cover - filtered above
            raise NotFound()
    journal = Journal.objects.filter(
        organization=organization, code=data.get("journal", "GEN")
    ).first()
    if journal is None:
        raise ValidationFailed(field_errors={"journal": ["Unknown journal."]})
    if entry_id:
        entry = (
            JournalEntry.objects.select_for_update()
            .filter(organization=organization, pk=entry_id)
            .first()
        )
        if entry is None:
            raise NotFound("Journal entry not found.")
        if entry.status != EntryStatus.DRAFT:
            raise EntryImmutable()
        if entry.source_id:
            raise BusinessRuleViolation(
                "System-generated entries cannot be edited.", code="entry_immutable"
            )
        entry.journal, entry.entry_date, entry.memo = (
            journal,
            data["entry_date"],
            data.get("memo", ""),
        )
        entry.updated_by = actor
        entry.save()
        entry.lines.all().delete()
    else:
        entry = JournalEntry.objects.create(
            organization=organization,
            journal=journal,
            entry_date=data["entry_date"],
            memo=data.get("memo", ""),
            created_by=actor,
            updated_by=actor,
        )
    JournalLine.objects.bulk_create(
        [
            JournalLine(
                organization=organization,
                entry=entry,
                line_no=i,
                account=ln.account,
                debit=ln.debit,
                credit=ln.credit,
                description=ln.description,
                created_by=actor,
                updated_by=actor,
            )
            for i, ln in enumerate(lines, start=1)
        ]
    )
    return entry


@transaction.atomic
def delete_draft_entry(*, organization: Organization, actor: User, entry_id: Any) -> None:
    entry = (
        JournalEntry.objects.select_for_update()
        .filter(organization=organization, pk=entry_id)
        .first()
    )
    if entry is None:
        raise NotFound("Journal entry not found.")
    if entry.status != EntryStatus.DRAFT:
        raise EntryImmutable()
    entry.delete()


@transaction.atomic
def post_draft_entry(*, organization: Organization, actor: User, entry_id: Any) -> JournalEntry:
    entry = (
        JournalEntry.objects.select_for_update()
        .select_related("journal")
        .filter(organization=organization, pk=entry_id)
        .first()
    )
    if entry is None:
        raise NotFound("Journal entry not found.")
    if entry.status != EntryStatus.DRAFT:
        raise AlreadyPosted("This entry is already posted.")
    lines = [
        LineSpec(ln.account, ln.debit, ln.credit, ln.description)
        for ln in entry.lines.select_related("account")
    ]
    _validate_lines(organization, lines)
    return _finalise_posting(organization, actor, entry)


@transaction.atomic
def reverse_journal_entry(
    *,
    organization: Organization,
    actor: User | None,
    entry_id: Any,
    reversal_date: dt.date | None = None,
    memo: str = "",
) -> JournalEntry:
    """Post a mirror entry (debits <-> credits) and link the two. The original stays untouched."""
    original = (
        JournalEntry.objects.select_for_update()
        .select_related("journal")
        .filter(organization=organization, pk=entry_id)
        .first()
    )
    if original is None:
        raise NotFound("Journal entry not found.")
    if original.status != EntryStatus.POSTED:
        raise BusinessRuleViolation(
            "Only posted entries can be reversed.", code="invalid_state_transition"
        )
    if original.reversed_by_entry_id or original.reverses_entry_id:
        raise BusinessRuleViolation(
            "This entry is already reversed or is itself a reversal.", code="already_reversed"
        )
    rev_date = reversal_date or _today(organization)
    if rev_date < original.entry_date:
        raise ValidationFailed(
            field_errors={"reversal_date": ["Cannot be before the original entry date."]}
        )
    reversal = JournalEntry.objects.create(
        organization=organization,
        journal=original.journal,
        entry_date=rev_date,
        memo=(memo or f"Reversal of {original.number}")[:255],
        source_type=original.source_type,
        source_id=original.source_id,
        reverses_entry=original,
        created_by=actor,
        updated_by=actor,
    )
    JournalLine.objects.bulk_create(
        [
            JournalLine(
                organization=organization,
                entry=reversal,
                line_no=ln.line_no,
                account_id=ln.account_id,
                debit=ln.credit,
                credit=ln.debit,
                description=ln.description,
                partner_type=ln.partner_type,
                partner_id=ln.partner_id,
                created_by=actor,
                updated_by=actor,
            )
            for ln in original.lines.all()
        ]
    )
    _finalise_posting(organization, actor, reversal)
    # The only change the immutability trigger allows on a posted entry:
    JournalEntry.objects.filter(pk=original.pk).update(reversed_by_entry=reversal)
    record(
        organization=organization,
        actor=actor,
        action="finance.entry_reversed",
        entity_type="journal_entry",
        entity_id=original.pk,
        entity_label=original.number,
        changes={"reversed_by": reversal.number},
    )
    return reversal


# --------------------------------------------------------------- accounts & tax
@transaction.atomic
def create_account(*, organization: Organization, actor: User, data: dict[str, Any]) -> Account:
    try:
        with transaction.atomic():
            acc = Account.objects.create(
                organization=organization, created_by=actor, updated_by=actor, **data
            )
    except IntegrityError as exc:
        raise ValidationFailed(
            field_errors={"code": ["An account with this code already exists."]}
        ) from exc
    record(
        organization=organization,
        actor=actor,
        action="finance.account_created",
        entity_type="account",
        entity_id=acc.pk,
        entity_label=str(acc),
    )
    return acc


@transaction.atomic
def update_account(
    *, organization: Organization, actor: User, account: Account, data: dict[str, Any]
) -> Account:
    used = JournalLine.objects.filter(account=account).exists()
    if used and "account_type" in data and data["account_type"] != account.account_type:
        raise BusinessRuleViolation(
            "The type of an account with postings cannot change.", code="account_in_use"
        )
    from apps.audit.services import diff

    before = {k: getattr(account, k) for k in data}
    for k, v in data.items():
        setattr(account, k, v)
    account.updated_by = actor
    try:
        with transaction.atomic():
            account.save()
    except IntegrityError as exc:
        raise ValidationFailed(
            field_errors={"code": ["An account with this code already exists."]}
        ) from exc
    record(
        organization=organization,
        actor=actor,
        action="finance.account_updated",
        entity_type="account",
        entity_id=account.pk,
        entity_label=str(account),
        changes=diff(before, {k: getattr(account, k) for k in data}),
    )
    return account


def ledger_has_postings(organization: Organization) -> bool:
    return JournalEntry.objects.filter(
        organization=organization, status=EntryStatus.POSTED
    ).exists()
