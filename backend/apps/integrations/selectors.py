"""The daily business summary used by the n8n daily-report workflow."""

from __future__ import annotations

import datetime as dt
from typing import TYPE_CHECKING, Any

from apps.inventory import selectors as stock
from apps.procurement import selectors as buying
from apps.sales import selectors as selling

if TYPE_CHECKING:
    from apps.organizations.models import Organization


def daily_summary(organization: Organization, day: dt.date) -> dict[str, Any]:
    """Sales and cash for ``day`` (usually yesterday), plus today's open positions."""
    sales = selling.sales_summary(organization, day, day, compare_previous=True)
    aging = selling.ar_aging(organization, day)
    low = stock.low_stock_items(organization, limit=20)
    return {
        "date": day,
        "currency": organization.base_currency,
        "locale": organization.locale,
        "sales": {
            "revenue": sales["revenue"],
            "invoices": sales["invoices"],
            "orders": sales["orders"],
            "previous_day_revenue": sales["previous"]["revenue"],
            "revenue_change_percent": sales["revenue_change_percent"],
        },
        "cash_collected": selling.cash_collected(organization, day, day),
        "receivables": {
            "total_open": aging["totals"]["total"],
            "overdue_total": aging["overdue_total"],
            "top_overdue_customers": [
                {"name": c["name"], "total": c["total"]} for c in aging["customers"][:5]
            ],
        },
        "payables": {
            k: v
            for k, v in buying.payables_due_soon(organization, day, days=7).items()
            if k in ("total_open", "overdue_total", "due_soon_total")
        },
        "low_stock_count": len(low),
        "low_stock": low[:10],
        "top_products": selling.top_products(organization, day, day, limit=5),
    }
