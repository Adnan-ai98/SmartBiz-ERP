"""Read-side queries for the ledger (balances, trial balance, general ledger)."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from django.db.models import Q, QuerySet, Sum

from apps.core.money import ZERO

from .models import DEBIT_NORMAL, Account, EntryStatus, JournalEntry, JournalLine

if TYPE_CHECKING:
    from apps.organizations.models import Organization


def posted_lines(organization: Organization) -> QuerySet[JournalLine]:
    return JournalLine.objects.filter(organization=organization, entry__status=EntryStatus.POSTED)


def account_balance(
    organization: Organization, account: Account, as_of: dt.date | None = None
) -> Decimal:
    """Signed balance in the account's normal direction (assets positive when debit)."""
    qs = posted_lines(organization).filter(account=account)
    if as_of:
        qs = qs.filter(entry__entry_date__lte=as_of)
    agg = qs.aggregate(d=Sum("debit"), c=Sum("credit"))
    d, c = agg["d"] or ZERO, agg["c"] or ZERO
    return d - c if account.account_type in DEBIT_NORMAL else c - d


def trial_balance(organization: Organization, as_of: dt.date | None = None) -> dict[str, Any]:
    flt = Q(lines__entry__status=EntryStatus.POSTED)
    if as_of:
        flt &= Q(lines__entry__entry_date__lte=as_of)
    rows = (
        Account.objects.filter(organization=organization)
        .annotate(d=Sum("lines__debit", filter=flt), c=Sum("lines__credit", filter=flt))
        .order_by("code")
    )
    out, td, tc = [], ZERO, ZERO
    for a in rows:
        d, c = a.d or ZERO, a.c or ZERO  # type: ignore[attr-defined]
        if not d and not c:
            continue
        net = d - c
        row_d, row_c = (net, ZERO) if net >= 0 else (ZERO, -net)
        td += row_d
        tc += row_c
        out.append(
            {
                "account_id": str(a.pk),
                "code": a.code,
                "name": a.name,
                "account_type": a.account_type,
                "debit": row_d,
                "credit": row_c,
            }
        )
    return {
        "as_of": as_of,
        "rows": out,
        "total_debit": td,
        "total_credit": tc,
        "balanced": td == tc,
    }


def general_ledger(
    organization: Organization, account: Account, date_from: dt.date | None, date_to: dt.date | None
) -> dict[str, Any]:
    """Lines of one account with a running balance (in the account's normal direction)."""
    sign = 1 if account.account_type in DEBIT_NORMAL else -1
    opening = ZERO
    if date_from:
        opening = account_balance(organization, account, date_from - dt.timedelta(days=1))
    qs = posted_lines(organization).filter(account=account).select_related("entry")
    if date_from:
        qs = qs.filter(entry__entry_date__gte=date_from)
    if date_to:
        qs = qs.filter(entry__entry_date__lte=date_to)
    running = opening
    lines = []
    for ln in qs.order_by("entry__entry_date", "entry__posted_at", "line_no"):
        running += sign * (ln.debit - ln.credit)
        lines.append(
            {
                "entry_id": str(ln.entry_id),
                "number": ln.entry.number,
                "date": ln.entry.entry_date,
                "memo": ln.entry.memo,
                "description": ln.description,
                "debit": ln.debit,
                "credit": ln.credit,
                "balance": running,
                "source_type": ln.entry.source_type,
            }
        )
    return {
        "account": {"id": str(account.pk), "code": account.code, "name": account.name},
        "opening_balance": opening,
        "closing_balance": running,
        "lines": lines,
    }


def journal_entries(organization: Organization) -> QuerySet[JournalEntry]:
    return (
        JournalEntry.objects.filter(organization=organization)
        .select_related("journal", "period", "posted_by", "reverses_entry", "reversed_by_entry")
        .prefetch_related("lines__account")
    )


# ------------------------------------------------------------------ statements
def _movements(
    organization: Organization,
    types: tuple[str, ...],
    date_from: dt.date | None,
    date_to: dt.date | None,
) -> list[dict[str, Any]]:
    """Per-account net movement (in the account's normal direction) for a date range."""
    flt = Q(lines__entry__status=EntryStatus.POSTED)
    if date_from:
        flt &= Q(lines__entry__entry_date__gte=date_from)
    if date_to:
        flt &= Q(lines__entry__entry_date__lte=date_to)
    rows = (
        Account.objects.filter(organization=organization, account_type__in=types)
        .annotate(d=Sum("lines__debit", filter=flt), c=Sum("lines__credit", filter=flt))
        .order_by("code")
    )
    out = []
    for a in rows:
        d, c = a.d or ZERO, a.c or ZERO  # type: ignore[attr-defined]
        if not d and not c:
            continue
        amount = d - c if a.account_type in DEBIT_NORMAL else c - d
        out.append(
            {
                "account_id": str(a.pk),
                "code": a.code,
                "name": a.name,
                "account_type": a.account_type,
                "subtype": a.subtype,
                "amount": amount,
            }
        )
    return out


def _section(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {"rows": rows, "total": sum((r["amount"] for r in rows), ZERO)}


def profit_and_loss(
    organization: Organization, date_from: dt.date | None, date_to: dt.date | None
) -> dict[str, Any]:
    """Income statement. Cost of sales = expense accounts with subtype ``cogs``."""
    income = _movements(organization, ("income",), date_from, date_to)
    expenses = _movements(organization, ("expense",), date_from, date_to)
    revenue = _section(income)
    cost = _section([r for r in expenses if r["subtype"] == "cogs"])
    opex = _section([r for r in expenses if r["subtype"] != "cogs"])
    gross = revenue["total"] - cost["total"]
    return {
        "from": date_from,
        "to": date_to,
        "revenue": revenue,
        "cost_of_sales": cost,
        "gross_profit": gross,
        "operating_expenses": opex,
        "net_profit": gross - opex["total"],
    }


def fiscal_year_start(organization: Organization, on: dt.date) -> dt.date:
    month = organization.fiscal_year_start_month
    year = on.year if on.month >= month else on.year - 1
    return dt.date(year, month, 1)


def balance_sheet(organization: Organization, as_of: dt.date) -> dict[str, Any]:
    """Assets = Liabilities + Equity, where equity includes profit not yet closed
    to retained earnings (current year and any earlier unclosed years)."""
    assets = _section(_movements(organization, ("asset",), None, as_of))
    liabilities = _section(_movements(organization, ("liability",), None, as_of))
    equity_rows = _movements(organization, ("equity",), None, as_of)
    fy_start = fiscal_year_start(organization, as_of)
    current = profit_and_loss(organization, fy_start, as_of)["net_profit"]
    prior = profit_and_loss(organization, None, fy_start - dt.timedelta(days=1))["net_profit"]
    if prior:
        equity_rows.append(
            {
                "account_id": None,
                "code": "",
                "name": "Profit from earlier years (not closed)",
                "account_type": "equity",
                "subtype": "earnings",
                "amount": prior,
            }
        )
    if current:
        equity_rows.append(
            {
                "account_id": None,
                "code": "",
                "name": "Profit for the current year",
                "account_type": "equity",
                "subtype": "earnings",
                "amount": current,
            }
        )
    equity = _section(equity_rows)
    total_le = liabilities["total"] + equity["total"]
    return {
        "as_of": as_of,
        "fiscal_year_start": fy_start,
        "assets": assets,
        "liabilities": liabilities,
        "equity": equity,
        "total_assets": assets["total"],
        "total_liabilities_and_equity": total_le,
        "difference": assets["total"] - total_le,
        "balanced": assets["total"] == total_le,
    }


def aging_bucket(days_overdue: int) -> str:
    if days_overdue <= 0:
        return "current"
    if days_overdue <= 30:
        return "1_30"
    if days_overdue <= 60:
        return "31_60"
    if days_overdue <= 90:
        return "61_90"
    return "over_90"


AGING_BUCKETS = ("current", "1_30", "31_60", "61_90", "over_90")


def build_aging(
    documents: list[dict[str, Any]], as_of: dt.date, partner_key: str
) -> dict[str, Any]:
    """Shared AR/AP aging maths. Each document dict needs: partner id/name,
    number, date, due_date, open_amount. Finance owns the maths; the sales and
    procurement apps supply their documents (finance can't import them)."""
    totals = dict.fromkeys(AGING_BUCKETS, ZERO)
    partners: dict[str, dict[str, Any]] = {}
    docs = []
    for d in documents:
        due = d["due_date"] or d["date"]
        days = (as_of - due).days
        bucket = aging_bucket(days)
        amount = d["open_amount"]
        totals[bucket] += amount
        p = partners.setdefault(
            d["partner_id"],
            {
                "id": d["partner_id"],
                "name": d["partner_name"],
                **dict.fromkeys(AGING_BUCKETS, ZERO),
                "total": ZERO,
            },
        )
        p[bucket] += amount
        p["total"] += amount
        docs.append({**d, "days_overdue": max(days, 0), "bucket": bucket})
    grand = sum(totals.values(), ZERO)
    return {
        "as_of": as_of,
        "buckets": list(AGING_BUCKETS),
        "totals": {**totals, "total": grand},
        "overdue_total": grand - totals["current"],
        partner_key: sorted(partners.values(), key=lambda p: (-p["total"], p["name"])),
        "documents": sorted(docs, key=lambda x: (-x["days_overdue"], x["number"])),
    }
