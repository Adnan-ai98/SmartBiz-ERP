"""Dashboard KPIs and charts (DSH-01..04). Each widget is computed only when the
caller holds the permission behind it, so hidden widgets never leak numbers."""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from django.db.models import Count, Sum

from apps.core.money import ZERO
from apps.finance import selectors as ledger
from apps.inventory import selectors as stock
from apps.procurement import selectors as buying
from apps.procurement.models import POStatus, PurchaseOrder
from apps.sales import selectors as selling
from apps.sales.models import SalesOrder, SOStatus

if TYPE_CHECKING:
    from apps.organizations.models import Organization

KPI_PERMISSIONS = {
    "revenue": "sales.view_reports",
    "receivables": "finance.view_receivables",
    "payables": "finance.view_payables",
    "low_stock": "inventory.view_stock",
    "open_sales_orders": "sales.view_order",
    "open_purchase_orders": "procurement.view_order",
}

CHART_PERMISSIONS = {
    "sales-trend": "sales.view_reports",
    "top-products": "sales.view_reports",
    "receivables-aging": "finance.view_receivables",
    "expenses-by-category": "finance.view_reports",
}


def kpis(
    organization: Organization, perms: Iterable[str], date_from: dt.date, date_to: dt.date
) -> dict[str, Any]:
    granted = set(perms)
    out: dict[str, Any] = {}
    if KPI_PERMISSIONS["revenue"] in granted:
        s = selling.sales_summary(organization, date_from, date_to)
        out["revenue"] = {
            "value": s["revenue"],
            "previous": s["previous"]["revenue"],
            "change_percent": s["revenue_change_percent"],
            "invoices": s["invoices"],
        }
    if KPI_PERMISSIONS["receivables"] in granted:
        a = selling.ar_aging(organization, date_to)
        out["receivables"] = {"value": a["totals"]["total"], "overdue": a["overdue_total"]}
    if KPI_PERMISSIONS["payables"] in granted:
        a = buying.ap_aging(organization, date_to)
        out["payables"] = {"value": a["totals"]["total"], "overdue": a["overdue_total"]}
    if KPI_PERMISSIONS["low_stock"] in granted:
        n = (
            stock.below_reorder(stock.stock_levels(organization))
            .filter(product__is_active=True)
            .count()
        )
        out["low_stock"] = {"value": n}
    if KPI_PERMISSIONS["open_sales_orders"] in granted:
        agg = SalesOrder.objects.filter(
            organization=organization, status=SOStatus.CONFIRMED
        ).aggregate(n=Count("id"), v=Sum("grand_total"))
        out["open_sales_orders"] = {"value": agg["n"], "amount": agg["v"] or ZERO}
    if KPI_PERMISSIONS["open_purchase_orders"] in granted:
        agg = PurchaseOrder.objects.filter(
            organization=organization, status=POStatus.CONFIRMED
        ).aggregate(n=Count("id"), v=Sum("grand_total"))
        out["open_purchase_orders"] = {"value": agg["n"], "amount": agg["v"] or ZERO}
    return {"from": date_from, "to": date_to, "kpis": out}


def grain_for(date_from: dt.date, date_to: dt.date) -> str:
    days = (date_to - date_from).days
    return "month" if days > 92 else "week" if days > 31 else "day"


def sales_trend(organization: Organization, date_from: dt.date, date_to: dt.date) -> dict[str, Any]:
    grain = grain_for(date_from, date_to)
    return {
        "grain": grain,
        "points": selling.revenue_series(organization, date_from, date_to, grain=grain),
    }


def top_products(
    organization: Organization, date_from: dt.date, date_to: dt.date
) -> dict[str, Any]:
    return {"products": selling.top_products(organization, date_from, date_to, limit=5)}


def receivables_aging(organization: Organization, date_to: dt.date) -> dict[str, Any]:
    a = selling.ar_aging(organization, date_to)
    return {
        "as_of": date_to,
        "buckets": [{"bucket": b, "amount": a["totals"][b]} for b in a["buckets"]],
        "total": a["totals"]["total"],
    }


def expenses_by_category(
    organization: Organization, date_from: dt.date, date_to: dt.date
) -> dict[str, Any]:
    pl = ledger.profit_and_loss(organization, date_from, date_to)
    rows = pl["cost_of_sales"]["rows"] + pl["operating_expenses"]["rows"]
    rows = sorted(rows, key=lambda r: -r["amount"])
    top, rest = rows[:6], rows[6:]
    cats = [{"name": r["name"], "amount": r["amount"]} for r in top if r["amount"]]
    other = sum((r["amount"] for r in rest), ZERO)
    if other:
        cats.append({"name": "Other", "amount": other})
    return {"categories": cats, "total": sum((c["amount"] for c in cats), ZERO)}
