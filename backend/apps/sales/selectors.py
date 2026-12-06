"""Read-side queries for sales: reconciliation, AR aging, overdue invoices and the
sales summaries used by reports, the AI assistant and n8n."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from django.db.models import Count, F, Q, Sum
from django.db.models.functions import TruncDate, TruncMonth, TruncWeek

from apps.core.money import ZERO
from apps.finance import selectors as ledger_selectors
from apps.finance.services import posting_account

from .models import (
    CreditNote,
    CustomerInvoice,
    CustomerInvoiceLine,
    CustomerPayment,
    DocStatus,
    SalesOrder,
    SOStatus,
)

if TYPE_CHECKING:
    from apps.organizations.models import Organization


def receivables_reconciliation(organization: Organization) -> dict[str, Any]:
    """Accounts Receivable ledger balance vs the open balance of posted invoices."""
    ar = posting_account(organization, "receivable")
    ledger_balance = ledger_selectors.account_balance(organization, ar)
    open_invoices: Decimal = (
        CustomerInvoice.objects.filter(
            organization=organization, status=DocStatus.POSTED
        ).aggregate(v=Sum(F("grand_total") - F("amount_paid") - F("amount_credited")))["v"]
        or ZERO
    )
    return {
        "account": {"id": str(ar.pk), "code": ar.code, "name": ar.name},
        "ledger_balance": ledger_balance,
        "subledger_balance": open_invoices,
        "difference": ledger_balance - open_invoices,
        "reconciled": ledger_balance == open_invoices,
    }


def open_invoices(organization: Organization, as_of: dt.date | None = None) -> Any:
    qs = CustomerInvoice.objects.filter(organization=organization, status=DocStatus.POSTED).filter(
        grand_total__gt=F("amount_paid") + F("amount_credited")
    )
    if as_of:
        qs = qs.filter(invoice_date__lte=as_of)
    return qs.select_related("customer")


def ar_aging(organization: Organization, as_of: dt.date) -> dict[str, Any]:
    """Open posted invoices by days past due. Uses today's open amounts for
    invoices dated on or before ``as_of``."""
    # values() rather than model instances: a big tenant can have thousands of open invoices.
    rows = open_invoices(organization, as_of).values_list(
        "pk",
        "number",
        "customer_id",
        "customer__name",
        "invoice_date",
        "due_date",
        "grand_total",
        "amount_paid",
        "amount_credited",
    )
    docs = [
        {
            "id": str(pk),
            "number": number,
            "partner_id": str(cust),
            "partner_name": name,
            "date": date,
            "due_date": due,
            "total": total,
            "open_amount": total - credited - paid,
        }
        for pk, number, cust, name, date, due, total, paid, credited in rows.iterator(2000)
    ]
    return ledger_selectors.build_aging(docs, as_of, "customers")


def overdue_invoices(organization: Organization, today: dt.date) -> list[dict[str, Any]]:
    rows = []
    for inv in open_invoices(organization).filter(due_date__lt=today).order_by("due_date"):
        rows.append(
            {
                "id": str(inv.pk),
                "number": inv.number,
                "invoice_date": inv.invoice_date,
                "due_date": inv.due_date,
                "days_overdue": (today - inv.due_date).days,  # type: ignore[operator]
                "grand_total": inv.grand_total,
                "amount_due": inv.amount_due,
                "customer": {
                    "id": str(inv.customer_id),
                    "name": inv.customer.name,
                    "email": inv.customer.email,
                },
            }
        )
    return rows


# ------------------------------------------------------------------ sales summaries
def _invoices_between(organization: Organization, date_from: dt.date, date_to: dt.date) -> Any:
    return CustomerInvoice.objects.filter(
        organization=organization,
        status=DocStatus.POSTED,
        invoice_date__gte=date_from,
        invoice_date__lte=date_to,
    )


def _credits_between(organization: Organization, date_from: dt.date, date_to: dt.date) -> Decimal:
    v = CreditNote.objects.filter(
        organization=organization,
        status=DocStatus.POSTED,
        credit_date__gte=date_from,
        credit_date__lte=date_to,
    ).aggregate(v=Sum("subtotal"))["v"]
    return v or ZERO


def _pct(cur: Decimal, prev: Decimal) -> Decimal | None:
    if not prev:
        return None
    return ((cur - prev) / prev * 100).quantize(Decimal("0.1"))


def _period_totals(organization: Organization, date_from: dt.date, date_to: dt.date) -> dict:
    inv = _invoices_between(organization, date_from, date_to).aggregate(
        net=Sum("subtotal"), gross=Sum("grand_total"), n=Count("id")
    )
    credits = _credits_between(organization, date_from, date_to)
    revenue = (inv["net"] or ZERO) - credits
    count = inv["n"] or 0
    orders = (
        SalesOrder.objects.filter(
            organization=organization, order_date__gte=date_from, order_date__lte=date_to
        )
        .exclude(status__in=[SOStatus.DRAFT, SOStatus.CANCELLED])
        .count()
    )
    return {
        "revenue": revenue,
        "invoiced_with_tax": inv["gross"] or ZERO,
        "credit_notes": credits,
        "invoices": count,
        "orders": orders,
        "average_invoice_value": (revenue / count).quantize(Decimal("0.01")) if count else ZERO,
    }


def sales_summary(
    organization: Organization,
    date_from: dt.date,
    date_to: dt.date,
    *,
    compare_previous: bool = True,
) -> dict[str, Any]:
    """Revenue = posted invoice subtotals (before tax) minus posted credit notes."""
    cur = _period_totals(organization, date_from, date_to)
    out: dict[str, Any] = {"from": date_from, "to": date_to, **cur}
    if compare_previous:
        days = (date_to - date_from).days + 1
        p_to = date_from - dt.timedelta(days=1)
        p_from = p_to - dt.timedelta(days=days - 1)
        prev = _period_totals(organization, p_from, p_to)
        out["previous"] = {"from": p_from, "to": p_to, **prev}
        out["revenue_change_percent"] = _pct(cur["revenue"], prev["revenue"])
    return out


def top_products(
    organization: Organization,
    date_from: dt.date,
    date_to: dt.date,
    *,
    limit: int = 10,
    by: str = "revenue",
) -> list[dict[str, Any]]:
    rows = (
        CustomerInvoiceLine.objects.filter(
            organization=organization,
            invoice__status=DocStatus.POSTED,
            invoice__invoice_date__gte=date_from,
            invoice__invoice_date__lte=date_to,
            product__isnull=False,
        )
        .values("product_id", "product__sku", "product__name")
        .annotate(revenue=Sum("subtotal"), quantity=Sum("quantity"))
        .order_by("-quantity" if by == "quantity" else "-revenue", "product__sku")[:limit]
    )
    return [
        {
            "product_id": str(r["product_id"]),
            "sku": r["product__sku"],
            "name": r["product__name"],
            "revenue": r["revenue"] or ZERO,
            "quantity": r["quantity"] or ZERO,
        }
        for r in rows
    ]


def top_customers(
    organization: Organization, date_from: dt.date, date_to: dt.date, *, limit: int = 10
) -> list[dict[str, Any]]:
    rows = (
        _invoices_between(organization, date_from, date_to)
        .values("customer_id", "customer__name")
        .annotate(revenue=Sum("subtotal"), invoices=Count("id"))
        .order_by("-revenue", "customer__name")[:limit]
    )
    return [
        {
            "customer_id": str(r["customer_id"]),
            "name": r["customer__name"],
            "revenue": r["revenue"] or ZERO,
            "invoices": r["invoices"],
        }
        for r in rows
    ]


_TRUNC = {"day": TruncDate, "week": TruncWeek, "month": TruncMonth}


def revenue_series(
    organization: Organization, date_from: dt.date, date_to: dt.date, *, grain: str = "week"
) -> list[dict[str, Any]]:
    """Revenue per day/week/month with empty periods filled with zero."""
    trunc = _TRUNC[grain]
    rows = (
        _invoices_between(organization, date_from, date_to)
        .annotate(p=trunc("invoice_date"))
        .values("p")
        .annotate(v=Sum("subtotal"))
    )
    found = {(r["p"].date() if isinstance(r["p"], dt.datetime) else r["p"]): r["v"] for r in rows}
    out, cur = [], period_start(date_from, grain)
    while cur <= date_to:
        out.append({"period": cur, "revenue": found.get(cur) or ZERO})
        cur = next_period(cur, grain)
    return out


def period_start(d: dt.date, grain: str) -> dt.date:
    if grain == "week":
        return d - dt.timedelta(days=d.weekday())
    if grain == "month":
        return d.replace(day=1)
    return d


def next_period(d: dt.date, grain: str) -> dt.date:
    if grain == "week":
        return d + dt.timedelta(days=7)
    if grain == "month":
        return (d.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
    return d + dt.timedelta(days=1)


def cash_collected(organization: Organization, date_from: dt.date, date_to: dt.date) -> Decimal:
    v = CustomerPayment.objects.filter(
        organization=organization, payment_date__gte=date_from, payment_date__lte=date_to
    ).aggregate(v=Sum("amount"))["v"]
    return v or ZERO


def product_demand(
    organization: Organization, product_id: Any, date_from: dt.date, date_to: dt.date
) -> Decimal:
    v = CustomerInvoiceLine.objects.filter(
        Q(invoice__status=DocStatus.POSTED)
        & Q(invoice__invoice_date__gte=date_from, invoice__invoice_date__lte=date_to),
        organization=organization,
        product_id=product_id,
    ).aggregate(v=Sum("quantity"))["v"]
    return v or ZERO
