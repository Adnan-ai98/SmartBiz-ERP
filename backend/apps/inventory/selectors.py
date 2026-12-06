from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from django.db.models import F, Q, QuerySet, Sum

from apps.core.money import ZERO
from apps.finance import selectors as ledger_selectors
from apps.finance.services import posting_account

from .models import Product, StockLevel, StockMovement

if TYPE_CHECKING:
    from apps.organizations.models import Organization


def products_with_stock(organization: Organization) -> QuerySet[Product]:
    return (
        Product.objects.filter(organization=organization)
        .select_related("category", "uom", "default_tax_rate")
        .annotate(
            on_hand=Sum("stock_levels__quantity_on_hand"), value=Sum("stock_levels__stock_value")
        )
    )


def stock_levels(organization: Organization) -> QuerySet[StockLevel]:
    return StockLevel.objects.filter(organization=organization).select_related(
        "product", "warehouse", "product__uom"
    )


def below_reorder(qs: QuerySet[StockLevel]) -> QuerySet[StockLevel]:
    return qs.filter(
        product__reorder_level__gt=0, quantity_on_hand__lte=F("product__reorder_level")
    )


def valuation(organization: Organization, as_of: dt.date | None = None) -> dict[str, Any]:
    """Stock value per product and warehouse as of a date, from the movement ledger itself."""
    qs = StockMovement.objects.filter(organization=organization)
    if as_of:
        qs = qs.filter(movement_date__lte=as_of)
    rows = (
        qs.values("product_id", "product__sku", "product__name", "warehouse_id", "warehouse__code")
        .annotate(quantity=Sum("quantity"), value=Sum("total_cost"))
        .order_by("product__sku", "warehouse__code")
    )
    out = [r for r in rows if r["quantity"] or r["value"]]
    total = sum((r["value"] for r in out), ZERO)
    return {"as_of": as_of, "rows": out, "total_value": total}


def inventory_reconciliation(
    organization: Organization, as_of: dt.date | None = None
) -> dict[str, Any]:
    """Inventory ledger account balance vs stock valuation (must be equal, INV-11)."""
    inv_account = posting_account(organization, "inventory")
    ledger_balance = ledger_selectors.account_balance(organization, inv_account, as_of)
    mv = StockMovement.objects.filter(organization=organization)
    if as_of:
        mv = mv.filter(movement_date__lte=as_of)
    stock_value = mv.aggregate(v=Sum("total_cost"))["v"] or ZERO
    unposted = (
        mv.filter(journal_entry__isnull=True)
        .exclude(total_cost=0)
        .exclude(movement_type__in=["transfer_in", "transfer_out"])
        .values("id", "movement_type", "movement_date", "total_cost", "product__sku")[:100]
    )
    # Ledger lines on the Inventory account whose entry has no stock movement behind it.
    lines = ledger_selectors.posted_lines(organization).filter(account=inv_account)
    if as_of:
        lines = lines.filter(entry__entry_date__lte=as_of)
    manual = lines.filter(~Q(entry__stock_movements__isnull=False)).values(
        "entry_id", "entry__number", "entry__entry_date", "debit", "credit"
    )[:100]
    difference: Decimal = ledger_balance - stock_value
    return {
        "as_of": as_of,
        "inventory_account": {
            "id": str(inv_account.pk),
            "code": inv_account.code,
            "name": inv_account.name,
        },
        "ledger_balance": ledger_balance,
        "stock_valuation": stock_value,
        "difference": difference,
        "reconciled": difference == 0,
        "unposted_movements": list(unposted),
        "entries_without_movements": list(manual),
    }


def low_stock_items(organization: Organization, *, limit: int = 50) -> list[dict[str, Any]]:
    """Product/warehouse pairs at or below the product's reorder level."""
    rows = below_reorder(stock_levels(organization)).filter(product__is_active=True)
    return [
        {
            "product_id": str(s.product_id),
            "sku": s.product.sku,
            "name": s.product.name,
            "warehouse": s.warehouse.name,
            "quantity_on_hand": s.quantity_on_hand,
            "reorder_level": s.product.reorder_level,
            "reorder_quantity": s.product.reorder_quantity,
            "uom": s.product.uom.code,
        }
        for s in rows.order_by("product__sku", "warehouse__name")[:limit]
    ]


def stock_status(
    organization: Organization, *, search: str = "", limit: int = 20
) -> list[dict[str, Any]]:
    qs = products_with_stock(organization).filter(is_active=True, product_type="stock")
    if search:
        qs = qs.filter(
            Q(sku__icontains=search)
            | Q(name__icontains=search)
            | Q(category__name__icontains=search)
        )
    out = []
    for p in qs.order_by("sku")[:limit]:
        on_hand = p.on_hand or ZERO  # type: ignore[attr-defined]
        out.append(
            {
                "product_id": str(p.pk),
                "sku": p.sku,
                "name": p.name,
                "category": p.category.name if p.category else None,
                "on_hand": on_hand,
                "stock_value": p.value or ZERO,  # type: ignore[attr-defined]
                "reorder_level": p.reorder_level,
                "below_reorder": p.reorder_level > 0 and on_hand <= p.reorder_level,
            }
        )
    return out


def weekly_issues(
    organization: Organization, product_id: Any, date_from: dt.date, date_to: dt.date
) -> dict[dt.date, Decimal]:
    """Quantity issued (sold/consumed, net of returns) per ISO week start."""
    from django.db.models.functions import TruncWeek

    rows = (
        StockMovement.objects.filter(
            organization=organization,
            product_id=product_id,
            movement_type__in=["issue", "return_in"],
            movement_date__gte=date_from,
            movement_date__lte=date_to,
        )
        .annotate(w=TruncWeek("movement_date"))
        .values("w")
        .annotate(q=Sum("quantity"))
    )
    out: dict[dt.date, Decimal] = {}
    for r in rows:
        w = r["w"].date() if isinstance(r["w"], dt.datetime) else r["w"]
        out[w] = -(r["q"] or ZERO)
    return out
