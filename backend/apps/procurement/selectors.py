"""Read-side queries for procurement: open bills, AP aging, subledger
reconciliation and purchasing status."""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING, Any

from django.db.models import F, Sum

from apps.core.money import ZERO
from apps.finance import selectors as ledger_selectors
from apps.finance.services import posting_account

from .models import (
    BillStatus,
    GoodsReceiptLine,
    POStatus,
    PRStatus,
    PurchaseOrder,
    PurchaseOrderLine,
    PurchaseRequest,
    ReceiptStatus,
    SupplierBill,
)

if TYPE_CHECKING:
    from apps.organizations.models import Organization


def _account(acc: Any) -> dict[str, str]:
    return {"id": str(acc.pk), "code": acc.code, "name": acc.name}


def payables_reconciliation(organization: Organization) -> dict[str, Any]:
    """AP account balance vs open supplier bills; GRNI balance vs received-not-billed value."""
    ap = posting_account(organization, "payable")
    grni = posting_account(organization, "grni")
    ap_ledger = ledger_selectors.account_balance(organization, ap)
    open_bills: Decimal = (
        SupplierBill.objects.filter(organization=organization, status=BillStatus.POSTED).aggregate(
            v=Sum(F("grand_total") - F("amount_paid"))
        )["v"]
        or ZERO
    )
    grni_ledger = ledger_selectors.account_balance(organization, grni)
    unbilled: Decimal = (
        GoodsReceiptLine.objects.filter(
            organization=organization, receipt__status=ReceiptStatus.POSTED
        ).aggregate(v=Sum(F("value") - F("value_billed")))["v"]
        or ZERO
    )
    return {
        "payables": {
            "account": _account(ap),
            "ledger_balance": ap_ledger,
            "subledger_balance": open_bills,
            "difference": ap_ledger - open_bills,
            "reconciled": ap_ledger == open_bills,
        },
        "grni": {
            "account": _account(grni),
            "ledger_balance": grni_ledger,
            "subledger_balance": unbilled,
            "difference": grni_ledger - unbilled,
            "reconciled": grni_ledger == unbilled,
        },
    }


def ap_aging(organization: Organization, as_of: Any) -> dict[str, Any]:
    """Open posted bills by days past due (today's open amounts, bills dated <= as_of)."""
    bills = (
        SupplierBill.objects.filter(
            organization=organization, status=BillStatus.POSTED, bill_date__lte=as_of
        )
        .filter(grand_total__gt=F("amount_paid"))
        .values_list(
            "pk",
            "number",
            "supplier_id",
            "supplier__name",
            "supplier_reference",
            "bill_date",
            "due_date",
            "grand_total",
            "amount_paid",
        )
    )
    docs = [
        {
            "id": str(pk),
            "number": number,
            "partner_id": str(sup),
            "partner_name": name,
            "supplier_reference": ref,
            "date": date,
            "due_date": due,
            "total": total,
            "open_amount": total - paid,
        }
        for pk, number, sup, name, ref, date, due, total, paid in bills.iterator(2000)
    ]
    return ledger_selectors.build_aging(docs, as_of, "suppliers")


def payables_due_soon(organization: Organization, today: Any, days: int = 14) -> dict[str, Any]:
    import datetime as dt

    aging = ap_aging(organization, today)
    horizon = today + dt.timedelta(days=days)
    soon = [
        d
        for d in aging["documents"]
        if d["bucket"] == "current" and (d["due_date"] or d["date"]) <= horizon
    ]
    return {
        "total_open": aging["totals"]["total"],
        "overdue_total": aging["overdue_total"],
        "due_within_days": days,
        "due_soon_total": sum((d["open_amount"] for d in soon), ZERO),
        "due_soon": soon[:20],
        "top_suppliers": aging["suppliers"][:5],
    }


def on_order_quantities(organization: Organization) -> dict[str, Decimal]:
    """Product id -> quantity ordered on confirmed POs and not yet received."""
    rows = (
        PurchaseOrderLine.objects.filter(
            organization=organization, order__status=POStatus.CONFIRMED, product__isnull=False
        )
        .values("product_id")
        .annotate(q=Sum(F("quantity") - F("quantity_received")))
    )
    return {str(r["product_id"]): r["q"] or ZERO for r in rows}


def purchase_status(organization: Organization) -> dict[str, Any]:
    open_pos = (
        PurchaseOrder.objects.filter(organization=organization, status=POStatus.CONFIRMED)
        .select_related("supplier")
        .order_by("expected_date", "order_date")
    )
    drafts = PurchaseOrder.objects.filter(organization=organization, status=POStatus.DRAFT).count()
    reqs = PurchaseRequest.objects.filter(organization=organization)
    return {
        "open_orders": open_pos.count(),
        "open_orders_value": open_pos.aggregate(v=Sum("grand_total"))["v"] or ZERO,
        "draft_orders": drafts,
        "orders": [
            {
                "number": po.number,
                "supplier": po.supplier.name,
                "order_date": po.order_date,
                "expected_date": po.expected_date,
                "grand_total": po.grand_total,
            }
            for po in open_pos[:20]
        ],
        "requests_pending_approval": reqs.filter(status=PRStatus.SUBMITTED).count(),
        "requests_approved_not_ordered": reqs.filter(status=PRStatus.APPROVED).count(),
    }
