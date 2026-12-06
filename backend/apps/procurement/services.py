"""
Procurement services. Every function that posts runs in one transaction:
lock the document, check quantities against locked lines, move stock, post
the journal entry, update the document. Either all of it happens or none.
"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.audit.services import record
from apps.automation.services import emit_event
from apps.core.documents import line_amounts, payment_status
from apps.core.exceptions import (
    BusinessRuleViolation,
    InvalidStateTransition,
    NotFound,
    PermissionDenied,
    ValidationFailed,
)
from apps.core.money import ZERO, quantize_money, quantize_unit, to_decimal
from apps.finance import services as ledger
from apps.finance.models import Account, PaymentMethod, TaxRate
from apps.inventory import services as stock
from apps.inventory.models import Product, ProductType, Warehouse
from apps.organizations.selectors import users_with_permission
from apps.organizations.services import next_code, next_document_number

from .models import (
    BillStatus,
    GoodsReceipt,
    GoodsReceiptLine,
    POStatus,
    PRStatus,
    PurchaseOrder,
    PurchaseOrderLine,
    PurchaseRequest,
    PurchaseRequestLine,
    ReceiptStatus,
    Supplier,
    SupplierBill,
    SupplierBillLine,
    SupplierPayment,
    SupplierPaymentAllocation,
    VarianceStatus,
)

if TYPE_CHECKING:
    from apps.accounts.models import User
    from apps.organizations.models import Organization


class BillExceedsReceipt(BusinessRuleViolation):
    code = "bill_exceeds_receipt"
    default_message = "The billed quantity is more than was received and not yet billed."


class ReceiptExceedsOrder(BusinessRuleViolation):
    code = "receipt_exceeds_order"
    default_message = "The received quantity is more than is still open on the order."


class PriceVarianceRequiresApproval(BusinessRuleViolation):
    code = "price_variance_requires_approval"
    default_message = (
        "The bill's price differs from the goods receipt by more than the tolerance "
        "and needs approval before posting."
    )


class PriceVarianceRejected(BusinessRuleViolation):
    code = "price_variance_rejected"
    default_message = "The bill's price variance was rejected. Correct the bill and save it again."


class AlreadyPosted(BusinessRuleViolation):
    code = "already_posted"
    default_message = "This document has already been posted."


# ------------------------------------------------------------------ helpers
def _get(model: Any, organization: Organization, pk: Any, label: str, *, lock: bool = False) -> Any:
    qs = model.objects.filter(organization=organization, pk=pk)
    if lock:
        qs = qs.select_for_update()
    obj = qs.first()
    if obj is None:
        raise NotFound(f"{label} not found.")
    return obj


def _same_org(organization: Organization, obj: Any, field: str) -> Any:
    if obj is not None and obj.organization_id != organization.pk:
        raise ValidationFailed(field_errors={field: ["Not found."]})
    return obj


def _today(organization: Organization) -> dt.date:
    return ledger._today(organization)


def _tax_percent(rate: TaxRate | None) -> Decimal:
    return rate.rate if rate is not None else ZERO


def _input_tax_account(organization: Organization, rate: TaxRate | None) -> Account:
    if rate is not None and rate.purchase_tax_account_id:
        return rate.purchase_tax_account  # type: ignore[return-value]
    return ledger.posting_account(organization, "input_tax")


def _audit(
    organization: Organization, actor: User | None, action: str, obj: Any, **changes: Any
) -> None:
    record(
        organization=organization,
        actor=actor,
        action=f"procurement.{action}",
        entity_type=obj._meta.model_name,
        entity_id=obj.pk,
        entity_label=str(obj),
        changes=changes,
    )


def _lock_rows(model: Any, ids: list[Any]) -> dict[Any, Any]:
    """Lock rows in primary-key order (a fixed order prevents deadlocks)."""
    rows = list(model.objects.select_for_update().filter(pk__in=ids).order_by("pk"))
    return {r.pk: r for r in rows}


def _require_draft(doc: Any) -> None:
    if doc.status != "draft":
        if doc.status == "posted":
            raise AlreadyPosted(details={"number": doc.number})
        raise InvalidStateTransition(f"This document is {doc.status}.")


# ------------------------------------------------------------------ suppliers
@transaction.atomic
def save_supplier(
    *,
    organization: Organization,
    actor: User,
    data: dict[str, Any],
    supplier: Supplier | None = None,
) -> Supplier:
    obj = supplier or Supplier(organization=organization, created_by=actor)
    if obj._state.adding and not data.get("code"):
        data = {
            **data,
            "code": next_code(organization=organization, doc_type="supplier", prefix="SUP"),
        }
    for k, v in data.items():
        setattr(obj, k, v)
    obj.updated_by = actor
    try:
        with transaction.atomic():
            obj.save()
    except IntegrityError as exc:
        raise ValidationFailed(field_errors={"code": ["This code is already used."]}) from exc
    _audit(organization, actor, "supplier_saved", obj)
    return obj


# ------------------------------------------------------------------ purchase orders
def _po_line_values(organization: Organization, raw: dict[str, Any]) -> dict[str, Any]:
    product: Product | None = _same_org(organization, raw.get("product"), "product")
    expense: Account | None = _same_org(organization, raw.get("expense_account"), "expense_account")
    rate: TaxRate | None = _same_org(organization, raw.get("tax_rate"), "tax_rate")
    if product is not None and not product.is_active:
        raise ValidationFailed(field_errors={"product": [f"{product.sku} is archived."]})
    is_stock = product is not None and product.product_type == ProductType.STOCK
    if not is_stock and expense is None:
        raise ValidationFailed(
            field_errors={
                "expense_account": ["Lines without a stocked product need an expense account."]
            }
        )
    if is_stock:
        expense = None
    qty, cost = (
        quantize_unit(to_decimal(raw["quantity"])),
        quantize_unit(to_decimal(raw["unit_cost"])),
    )
    if qty <= 0:
        raise ValidationFailed(field_errors={"quantity": ["Must be greater than zero."]})
    if cost < 0:
        raise ValidationFailed(field_errors={"unit_cost": ["Cannot be negative."]})
    pct = _tax_percent(rate)
    subtotal, tax, total = line_amounts(qty, cost, pct)
    return {
        "product": product,
        "expense_account": expense,
        "tax_rate": rate,
        "tax_percent": pct,
        "description": raw.get("description") or (product.name if product else ""),
        "quantity": qty,
        "unit_cost": cost,
        "subtotal": subtotal,
        "tax_amount": tax,
        "total": total,
    }


@transaction.atomic
def save_purchase_order(
    *, organization: Organization, actor: User, data: dict[str, Any], order_id: Any = None
) -> PurchaseOrder:
    lines = data.get("lines") or []
    if not lines:
        raise ValidationFailed(field_errors={"lines": ["Add at least one line."]})
    supplier = _same_org(organization, data["supplier"], "supplier")
    warehouse = _same_org(
        organization,
        data.get("warehouse") or Warehouse.objects.get(organization=organization, is_default=True),
        "warehouse",
    )
    if order_id:
        po = _get(PurchaseOrder, organization, order_id, "Purchase order", lock=True)
        _require_draft(po)
        po.lines.all().delete()
    else:
        po = PurchaseOrder(organization=organization, created_by=actor)
    po.supplier, po.warehouse = supplier, warehouse
    po.order_date = data.get("order_date") or _today(organization)
    po.expected_date = data.get("expected_date")
    po.supplier_reference = data.get("supplier_reference", "")
    po.notes = data.get("notes", "")
    po.updated_by = actor
    values = [_po_line_values(organization, raw) for raw in lines]
    po.subtotal = sum((v["subtotal"] for v in values), ZERO)
    po.tax_total = sum((v["tax_amount"] for v in values), ZERO)
    po.grand_total = po.subtotal + po.tax_total
    po.save()
    PurchaseOrderLine.objects.bulk_create(
        [
            PurchaseOrderLine(
                organization=organization,
                order=po,
                line_no=i,
                created_by=actor,
                updated_by=actor,
                **v,
            )
            for i, v in enumerate(values, start=1)
        ]
    )
    _audit(organization, actor, "order_saved", po, total=str(po.grand_total))
    return po


@transaction.atomic
def confirm_purchase_order(
    *, organization: Organization, actor: User, order_id: Any
) -> PurchaseOrder:
    po = _get(PurchaseOrder, organization, order_id, "Purchase order", lock=True)
    if po.status != POStatus.DRAFT:
        raise InvalidStateTransition(
            f"Only draft orders can be confirmed (this one is {po.status})."
        )
    if not po.supplier.is_active:
        raise BusinessRuleViolation("The supplier is archived.", code="supplier_inactive")
    po.number = next_document_number(
        organization=organization, doc_type="purchase_order", prefix="PO", on_date=po.order_date
    )
    po.status = POStatus.CONFIRMED
    po.confirmed_at = timezone.now()
    po.updated_by = actor
    po.save()
    _audit(organization, actor, "order_confirmed", po)
    emit_event(
        organization=organization,
        event_type="procurement.order_confirmed",
        payload={
            "purchase_order_id": po.pk,
            "number": po.number,
            "supplier_id": po.supplier_id,
            "grand_total": po.grand_total,
        },
    )
    return po


@transaction.atomic
def cancel_purchase_order(
    *, organization: Organization, actor: User, order_id: Any
) -> PurchaseOrder:
    po = _get(PurchaseOrder, organization, order_id, "Purchase order", lock=True)
    if po.status not in (POStatus.DRAFT, POStatus.CONFIRMED):
        raise InvalidStateTransition(f"A {po.status} order can't be cancelled.")
    if (
        po.lines.filter(quantity_received__gt=0).exists()
        or po.lines.filter(quantity_billed__gt=0).exists()
    ):
        raise BusinessRuleViolation(
            "Goods were already received or billed on this order.", code="order_in_progress"
        )
    po.status = POStatus.CANCELLED
    po.updated_by = actor
    po.save()
    _audit(organization, actor, "order_cancelled", po)
    return po


def _maybe_close_po(po: PurchaseOrder) -> None:
    lines = list(po.lines.all())
    received = all(
        ln.product is None or ln.expense_account_id or ln.quantity_received >= ln.quantity
        for ln in lines
    )
    billed = all(ln.quantity_billed >= ln.quantity for ln in lines)
    if po.status == POStatus.CONFIRMED and received and billed:
        po.status = POStatus.CLOSED
        po.save(update_fields=["status", "updated_at"])


# ------------------------------------------------------------------ goods receipts
@transaction.atomic
def create_receipt(
    *, organization: Organization, actor: User, order_id: Any, data: dict[str, Any]
) -> GoodsReceipt:
    po = _get(PurchaseOrder, organization, order_id, "Purchase order")
    if po.status != POStatus.CONFIRMED:
        raise InvalidStateTransition("Goods can only be received on a confirmed order.")
    lines = [ln for ln in data.get("lines") or [] if to_decimal(ln["quantity"]) > 0]
    if not lines:
        raise ValidationFailed(field_errors={"lines": ["Enter a quantity for at least one line."]})
    warehouse = _same_org(organization, data.get("warehouse") or po.warehouse, "warehouse")
    receipt = GoodsReceipt.objects.create(
        organization=organization,
        purchase_order=po,
        warehouse=warehouse,
        receipt_date=data.get("receipt_date") or _today(organization),
        supplier_delivery_note=data.get("supplier_delivery_note", ""),
        notes=data.get("notes", ""),
        created_by=actor,
        updated_by=actor,
    )
    for raw in lines:
        ol = raw["order_line"]
        ol = (
            ol
            if isinstance(ol, PurchaseOrderLine)
            else PurchaseOrderLine.objects.filter(pk=ol).first()
        )
        if ol is None or ol.order_id != po.pk:
            raise ValidationFailed(
                field_errors={"lines": ["A line does not belong to this order."]}
            )
        if ol.product is None or ol.expense_account_id:
            raise ValidationFailed(
                field_errors={"lines": [f"Line {ol.line_no} is not a stocked item."]}
            )
        GoodsReceiptLine.objects.create(
            organization=organization,
            receipt=receipt,
            order_line=ol,
            product=ol.product,
            quantity=quantize_unit(to_decimal(raw["quantity"])),
            unit_cost=ol.unit_cost,
            created_by=actor,
            updated_by=actor,
        )
    return receipt


@transaction.atomic
def post_receipt(*, organization: Organization, actor: User, receipt_id: Any) -> GoodsReceipt:
    """Stock in at PO cost, Dr Inventory / Cr GRNI. Exactly once per receipt."""
    receipt = _get(GoodsReceipt, organization, receipt_id, "Goods receipt", lock=True)
    _require_draft(receipt)
    rlines = list(receipt.lines.select_related("product"))
    order_lines = _lock_rows(PurchaseOrderLine, [rl.order_line_id for rl in rlines])
    movements = []
    for rl in rlines:
        ol = order_lines[rl.order_line_id]
        open_qty = ol.quantity - ol.quantity_received
        if rl.quantity > open_qty:
            raise ReceiptExceedsOrder(
                f"Line {ol.line_no}: only {open_qty.normalize():f} still open on the order.",
                details={
                    "order_line_id": str(ol.pk),
                    "open": str(open_qty),
                    "requested": str(rl.quantity),
                },
            )
        mv = stock.receive_stock(
            organization=organization,
            actor=actor,
            product=rl.product,
            warehouse=receipt.warehouse,
            quantity=rl.quantity,
            unit_cost=ol.unit_cost,
            movement_date=receipt.receipt_date,
            source_type="goods_receipt",
            source_id=receipt.pk,
            source_line_id=rl.pk,
        )
        movements.append(mv)
        rl.unit_cost, rl.value = ol.unit_cost, mv.total_cost
        rl.save(update_fields=["unit_cost", "value", "updated_at"])
        ol.quantity_received += rl.quantity
        ol.save(update_fields=["quantity_received", "updated_at"])
    value = sum((m.total_cost for m in movements), ZERO)
    receipt.number = next_document_number(
        organization=organization,
        doc_type="goods_receipt",
        prefix="GRN",
        on_date=receipt.receipt_date,
    )
    if value:
        memo = f"Goods receipt {receipt.number} ({receipt.purchase_order.number})"
        partner = {"partner_type": "supplier", "partner_id": receipt.purchase_order.supplier_id}
        entry = ledger.post_journal_entry(
            organization=organization,
            actor=actor,
            journal_code="PUR",
            entry_date=receipt.receipt_date,
            memo=memo,
            lines=[
                ledger.debit(ledger.posting_account(organization, "inventory"), value, memo),
                ledger.credit(ledger.posting_account(organization, "grni"), value, memo, **partner),
            ],
            source_type="goods_receipt",
            source_id=receipt.pk,
        )
        stock.link_movements_to_entry(movements, entry)
        receipt.journal_entry = entry
    receipt.status = ReceiptStatus.POSTED
    receipt.posted_at = timezone.now()
    receipt.updated_by = actor
    receipt.save()
    _maybe_close_po(receipt.purchase_order)
    _audit(organization, actor, "goods_received", receipt, value=str(value))
    emit_event(
        organization=organization,
        event_type="procurement.goods_received",
        payload={
            "receipt_id": receipt.pk,
            "number": receipt.number,
            "purchase_order_id": receipt.purchase_order_id,
            "value": value,
        },
    )
    return receipt


@transaction.atomic
def delete_draft(*, organization: Organization, actor: User, model: Any, pk: Any) -> None:
    doc = _get(model, organization, pk, model._meta.verbose_name.capitalize(), lock=True)
    if doc.status != "draft":
        raise InvalidStateTransition("Only drafts can be deleted.")
    _audit(organization, actor, f"{model._meta.model_name}_draft_deleted", doc)
    doc.delete()


# ------------------------------------------------------------------ supplier bills
@transaction.atomic
def save_bill(
    *, organization: Organization, actor: User, data: dict[str, Any], bill_id: Any = None
) -> SupplierBill:
    """Create or replace a draft bill. Quantities are checked again when posting."""
    supplier = _same_org(organization, data["supplier"], "supplier")
    po = _same_org(organization, data.get("purchase_order"), "purchase_order")
    raw_lines = data.get("lines") or []
    if not raw_lines:
        raise ValidationFailed(field_errors={"lines": ["Add at least one line."]})
    if bill_id:
        bill = _get(SupplierBill, organization, bill_id, "Supplier bill", lock=True)
        _require_draft(bill)
        bill.lines.all().delete()
    else:
        bill = SupplierBill(organization=organization, created_by=actor)
    bill.supplier, bill.purchase_order = supplier, po
    bill.supplier_reference = data.get("supplier_reference", "")
    bill.bill_date = data.get("bill_date") or _today(organization)
    bill.due_date = data.get("due_date") or bill.bill_date + dt.timedelta(
        days=supplier.payment_terms_days
    )
    bill.notes = data.get("notes", "")
    bill.updated_by = actor
    bill.save()
    total_sub = total_tax = ZERO
    for i, raw in enumerate(raw_lines, start=1):
        rl: GoodsReceiptLine | None = _same_org(
            organization, raw.get("receipt_line"), "receipt_line"
        )
        ol: PurchaseOrderLine | None = _same_org(organization, raw.get("order_line"), "order_line")
        expense: Account | None = _same_org(
            organization, raw.get("expense_account"), "expense_account"
        )
        rate: TaxRate | None = _same_org(organization, raw.get("tax_rate"), "tax_rate")
        product = None
        if rl is not None:
            receipt = rl.receipt
            if (
                receipt.status != ReceiptStatus.POSTED
                or receipt.purchase_order.supplier_id != supplier.pk
            ):
                raise ValidationFailed(
                    field_errors={"lines": [f"Line {i}: pick a posted receipt from this supplier."]}
                )
            ol, product, expense = rl.order_line, rl.product, None
            if rate is None and "tax_rate" not in raw:
                rate = ol.tax_rate
        elif ol is not None:
            if ol.order.supplier_id != supplier.pk:
                raise ValidationFailed(
                    field_errors={"lines": [f"Line {i}: the order line is from another supplier."]}
                )
            if not ol.expense_account_id:
                raise ValidationFailed(
                    field_errors={
                        "lines": [
                            f"Line {i}: stocked items are billed against their goods receipt (three-way match)."
                        ]
                    }
                )
            expense, product = ol.expense_account, ol.product
        elif expense is None:
            raise ValidationFailed(
                field_errors={"lines": [f"Line {i}: choose a receipt line or an expense account."]}
            )
        qty = quantize_unit(to_decimal(raw["quantity"]))
        default_cost = (
            rl.unit_cost if rl is not None else (ol.unit_cost if ol is not None else ZERO)
        )
        cost = quantize_unit(to_decimal(raw.get("unit_cost", default_cost)))
        if qty <= 0 or cost < 0:
            raise ValidationFailed(
                field_errors={"lines": [f"Line {i}: quantity must be > 0 and cost >= 0."]}
            )
        pct = _tax_percent(rate)
        sub, tax, tot = line_amounts(qty, cost, pct)
        variance = (
            _line_variance(qty, cost, rl.unit_cost)
            if rl is not None
            else {"receipt_unit_cost": None, "variance_amount": ZERO, "variance_percent": None}
        )
        SupplierBillLine.objects.create(
            organization=organization,
            bill=bill,
            line_no=i,
            receipt_line=rl,
            **variance,
            order_line=ol,
            product=product,
            expense_account=expense,
            description=raw.get("description") or (product.name if product else ""),
            quantity=qty,
            unit_cost=cost,
            tax_rate=rate,
            tax_percent=pct,
            subtotal=sub,
            tax_amount=tax,
            total=tot,
            created_by=actor,
            updated_by=actor,
        )
        total_sub += sub
        total_tax += tax
    bill.subtotal, bill.tax_total, bill.grand_total = total_sub, total_tax, total_sub + total_tax
    # Any edit re-assesses the variance, so an earlier approval or rejection never carries over.
    bill.variance_status, bill.price_variance_total = _assess_variance(
        organization, list(bill.lines.all())
    )
    bill.variance_decided_by, bill.variance_decided_at, bill.variance_comment = None, None, ""
    bill.save(
        update_fields=[
            "subtotal",
            "tax_total",
            "grand_total",
            "variance_status",
            "price_variance_total",
            "variance_decided_by",
            "variance_decided_at",
            "variance_comment",
        ]
    )
    _audit(
        organization,
        actor,
        "bill_saved",
        bill,
        total=str(bill.grand_total),
        variance_status=bill.variance_status,
        price_variance=str(bill.price_variance_total),
    )
    if bill.variance_status == VarianceStatus.PENDING_APPROVAL:
        emit_event(
            organization=organization,
            event_type="procurement.price_variance_approval_requested",
            payload={
                "bill_id": bill.pk,
                "supplier_id": bill.supplier_id,
                "supplier_reference": bill.supplier_reference,
                "price_variance_total": bill.price_variance_total,
                "approvers": users_with_permission(
                    organization=organization, code="procurement.approve_price_variance"
                ),
            },
        )
    return bill


# ------------------------------------------------------------------ price variance (D11)
def _line_variance(qty: Decimal, billed_cost: Decimal, receipt_cost: Decimal) -> dict[str, Any]:
    """Variance of one stock line against its goods receipt cost (the baseline)."""
    amount = quantize_money(qty * billed_cost) - quantize_money(qty * receipt_cost)
    percent = (
        quantize_unit((billed_cost - receipt_cost) * 100 / receipt_cost) if receipt_cost else None
    )
    return {
        "receipt_unit_cost": receipt_cost,
        "variance_amount": amount,
        "variance_percent": percent,
    }


def _over_tolerance(ln: SupplierBillLine, tolerance: Decimal) -> bool:
    """|billed - receipt| / receipt > tolerance %. Exactly at the tolerance posts automatically."""
    rc = ln.receipt_unit_cost
    if rc is None or ln.unit_cost == rc:
        return False
    if rc == 0:
        return True  # any price for goods received at zero cost is an unbounded variance
    return abs(ln.unit_cost - rc) * 100 > tolerance * rc


def _assess_variance(
    organization: Organization, lines: list[SupplierBillLine]
) -> tuple[str, Decimal]:
    total = sum((ln.variance_amount for ln in lines if ln.receipt_line_id), ZERO)
    priced_differently = [
        ln for ln in lines if ln.receipt_line_id and ln.unit_cost != ln.receipt_unit_cost
    ]
    if not priced_differently:
        return VarianceStatus.NONE, total
    tolerance = organization.price_variance_tolerance_percent
    if any(_over_tolerance(ln, tolerance) for ln in priced_differently):
        return VarianceStatus.PENDING_APPROVAL, total
    return VarianceStatus.WITHIN_TOLERANCE, total


@transaction.atomic
def decide_price_variance(
    *, organization: Organization, actor: User, bill_id: Any, approve: bool, comment: str = ""
) -> SupplierBill:
    """Approve or reject a draft bill's above-tolerance price variance (D11).

    The view checks ``procurement.approve_price_variance``. Separation of duties: the user
    who created the bill or last edited it can't decide its variance, whatever their role
    (Owners included). Editing the bill afterwards resets the decision, so what was
    approved is exactly what gets posted.
    """
    bill = _get(SupplierBill, organization, bill_id, "Supplier bill", lock=True)
    _require_draft(bill)
    if actor.pk in {bill.created_by_id, bill.updated_by_id}:
        raise PermissionDenied(
            "You created or last edited this bill, so another authorized user must "
            "approve or reject its price variance.",
            code="price_variance_self_approval",
            details={"bill_id": str(bill.pk)},
        )
    if bill.variance_status != VarianceStatus.PENDING_APPROVAL:
        raise InvalidStateTransition(
            "Only a bill whose price variance is awaiting approval can be decided "
            f"(this one is {bill.get_variance_status_display().lower()}).",
            code="price_variance_not_pending",
        )
    comment = (comment or "").strip()
    if not approve and not comment:
        raise ValidationFailed(field_errors={"comment": ["Say why the variance is rejected."]})
    bill.variance_status = VarianceStatus.APPROVED if approve else VarianceStatus.REJECTED
    bill.variance_decided_by = actor
    bill.variance_decided_at = timezone.now()
    bill.variance_comment = comment
    # updated_by stays the bill's last editor: deciding is not editing the bill.
    bill.save(
        update_fields=[
            "variance_status",
            "variance_decided_by",
            "variance_decided_at",
            "variance_comment",
            "updated_at",
        ]
    )
    lines = [
        {
            "line_no": ln.line_no,
            "receipt_unit_cost": str(ln.receipt_unit_cost),
            "billed_unit_cost": str(ln.unit_cost),
            "variance": str(ln.variance_amount),
            "variance_percent": None if ln.variance_percent is None else str(ln.variance_percent),
        }
        for ln in bill.lines.filter(receipt_line__isnull=False)
    ]
    _audit(
        organization,
        actor,
        "price_variance_approved" if approve else "price_variance_rejected",
        bill,
        price_variance=str(bill.price_variance_total),
        tolerance_percent=str(organization.price_variance_tolerance_percent),
        comment=comment,
        lines=lines,
    )
    emit_event(
        organization=organization,
        event_type="procurement.price_variance_decided",
        payload={
            "bill_id": bill.pk,
            "supplier_id": bill.supplier_id,
            "decision": bill.variance_status,
            "price_variance_total": bill.price_variance_total,
            "comment": comment,
            "decided_by": actor.full_name,
        },
    )
    return bill


def _check_price_variance(
    organization: Organization,
    bill: SupplierBill,
    lines: list[SupplierBillLine],
    receipt_lines: dict[Any, GoodsReceiptLine],
) -> None:
    """Re-assess the variance from the locked receipt lines and enforce the approval rule."""
    for ln in lines:
        if ln.receipt_line_id:
            rl = receipt_lines[ln.receipt_line_id]
            for k, v in _line_variance(ln.quantity, ln.unit_cost, rl.unit_cost).items():
                setattr(ln, k, v)
    assessed, total = _assess_variance(organization, lines)
    if assessed == VarianceStatus.PENDING_APPROVAL:
        details = {
            "tolerance_percent": str(organization.price_variance_tolerance_percent),
            "price_variance": str(total),
            "lines": [
                {
                    "line_no": ln.line_no,
                    "receipt_unit_cost": str(ln.receipt_unit_cost),
                    "billed_unit_cost": str(ln.unit_cost),
                    "variance": str(ln.variance_amount),
                    "variance_percent": (
                        None if ln.variance_percent is None else str(ln.variance_percent)
                    ),
                }
                for ln in lines
                if ln.receipt_line_id and ln.unit_cost != ln.receipt_unit_cost
            ],
        }
        if bill.variance_status == VarianceStatus.REJECTED:
            raise PriceVarianceRejected(details=details)
        if bill.variance_status != VarianceStatus.APPROVED or bill.price_variance_total != total:
            raise PriceVarianceRequiresApproval(details=details)
    elif bill.variance_status != VarianceStatus.APPROVED:
        # e.g. the tolerance was raised after saving: re-assessed, no approval needed.
        bill.variance_status = assessed
    for ln in lines:
        if ln.receipt_line_id:
            ln.save(
                update_fields=[
                    "receipt_unit_cost",
                    "variance_amount",
                    "variance_percent",
                    "updated_at",
                ]
            )


@transaction.atomic
def post_bill(*, organization: Organization, actor: User, bill_id: Any) -> SupplierBill:
    """Clear GRNI for received goods, expense the rest, Dr input tax, Cr Accounts Payable.

    Price variance policy (decision D11, approved 2026-12-04). For a receipt line billed at
    a different unit cost, GRNI is still cleared at the receipt value; the variance
    (billed value - receipt value) is split by the share of that quantity still on hand
    in the receiving warehouse: the on-hand share revalues Inventory (weighted average
    recomputed), the sold/consumed share goes to Purchase Price Variance, which also takes
    rounding. A variance above the organization's tolerance (default 5%) must be approved
    first (``decide_price_variance``). Everything is one balanced journal entry.
    """
    bill = _get(SupplierBill, organization, bill_id, "Supplier bill", lock=True)
    _require_draft(bill)
    if not bill.supplier.is_active:
        raise BusinessRuleViolation("The supplier is archived.", code="supplier_inactive")
    if (
        bill.supplier_reference
        and SupplierBill.objects.filter(
            organization=organization,
            supplier=bill.supplier,
            supplier_reference=bill.supplier_reference,
            status=BillStatus.POSTED,
        ).exists()
    ):
        raise BusinessRuleViolation(
            f"A posted bill from this supplier already has reference {bill.supplier_reference}.",
            code="duplicate_supplier_reference",
        )
    lines = list(bill.lines.select_related("expense_account", "tax_rate"))
    receipt_lines = _lock_rows(
        GoodsReceiptLine, [ln.receipt_line_id for ln in lines if ln.receipt_line_id]
    )
    order_lines = _lock_rows(
        PurchaseOrderLine, [ln.order_line_id for ln in lines if ln.order_line_id]
    )
    _check_price_variance(organization, bill, lines, receipt_lines)
    debits: dict[Any, Decimal] = defaultdict(lambda: ZERO)  # account -> amount
    accounts: dict[Any, Account] = {}
    grni = ledger.posting_account(organization, "grni")
    inventory_acc = ledger.posting_account(organization, "inventory")
    ppv_acc = ledger.posting_account(organization, "price_variance")
    revaluations: list[Any] = []
    variance_split: list[dict[str, str]] = []
    total_sub = total_tax = ZERO
    for ln in lines:
        if ln.receipt_line_id:
            rl = receipt_lines[ln.receipt_line_id]
            remaining = rl.quantity - rl.quantity_billed
            if ln.quantity > remaining:
                raise BillExceedsReceipt(
                    f"Line {ln.line_no}: only {remaining.normalize():f} received and not yet billed.",
                    details={
                        "line_no": ln.line_no,
                        "receipt_line_id": str(rl.pk),
                        "unbilled": str(remaining),
                        "requested": str(ln.quantity),
                    },
                )
            # GRNI is always cleared at the receipt value of the billed quantity (the last
            # bill takes the remainder, so GRNI ends at 0.00, never a stray cent).
            value = (
                rl.value - rl.value_billed
                if ln.quantity == remaining
                else quantize_money(ln.quantity * rl.unit_cost)
            )
            if ln.unit_cost == rl.unit_cost:
                if value != ln.subtotal:
                    ln.subtotal = value
                    ln.tax_amount = quantize_money(value * ln.tax_percent / 100)
                    ln.total = ln.subtotal + ln.tax_amount
                    ln.save(update_fields=["subtotal", "tax_amount", "total", "updated_at"])
            else:
                variance = ln.subtotal - value
                to_inventory, movement = stock.absorb_cost_variance(
                    organization=organization,
                    actor=actor,
                    product=rl.product,
                    warehouse=rl.receipt.warehouse,
                    quantity=ln.quantity,
                    variance=variance,
                    movement_date=bill.bill_date,
                    memo=f"Purchase price variance, bill line {ln.line_no}",
                    source_type="supplier_bill",
                    source_id=bill.pk,
                    source_line_id=ln.pk,
                )
                if movement is not None:
                    revaluations.append(movement)
                to_ppv = variance - to_inventory
                debits[inventory_acc.pk] += to_inventory
                accounts[inventory_acc.pk] = inventory_acc
                debits[ppv_acc.pk] += to_ppv
                accounts[ppv_acc.pk] = ppv_acc
                ln.variance_amount = variance
                ln.variance_to_inventory, ln.variance_to_ppv = to_inventory, to_ppv
                ln.save(
                    update_fields=[
                        "variance_amount",
                        "variance_to_inventory",
                        "variance_to_ppv",
                        "updated_at",
                    ]
                )
                variance_split.append(
                    {
                        "line_no": str(ln.line_no),
                        "receipt_unit_cost": str(rl.unit_cost),
                        "billed_unit_cost": str(ln.unit_cost),
                        "variance": str(variance),
                        "to_inventory": str(to_inventory),
                        "to_ppv": str(to_ppv),
                    }
                )
            rl.quantity_billed += ln.quantity
            rl.value_billed += value
            rl.save(update_fields=["quantity_billed", "value_billed", "updated_at"])
            debits[grni.pk] += value
            accounts[grni.pk] = grni
        else:
            acc = ln.expense_account
            assert acc is not None
            debits[acc.pk] += ln.subtotal
            accounts[acc.pk] = acc
        if ln.order_line_id:
            ol = order_lines[ln.order_line_id]
            if not ln.receipt_line_id and ol.quantity_billed + ln.quantity > ol.quantity:
                raise BusinessRuleViolation(
                    f"Line {ln.line_no}: more than ordered.",
                    code="bill_exceeds_order",
                    details={"open": str(ol.quantity - ol.quantity_billed)},
                )
            ol.quantity_billed += ln.quantity
            ol.save(update_fields=["quantity_billed", "updated_at"])
        if ln.tax_amount:
            tax_acc = _input_tax_account(organization, ln.tax_rate)
            debits[tax_acc.pk] += ln.tax_amount
            accounts[tax_acc.pk] = tax_acc
        total_sub += ln.subtotal
        total_tax += ln.tax_amount
    bill.subtotal, bill.tax_total, bill.grand_total = total_sub, total_tax, total_sub + total_tax
    bill.number = next_document_number(
        organization=organization, doc_type="supplier_bill", prefix="BILL", on_date=bill.bill_date
    )
    memo = f"Supplier bill {bill.number} {bill.supplier.name}" + (
        f" ({bill.supplier_reference})" if bill.supplier_reference else ""
    )
    partner = {"partner_type": "supplier", "partner_id": bill.supplier_id}
    entry_lines = [ledger.debit(accounts[k], v, memo) for k, v in debits.items() if v]
    entry_lines.append(
        ledger.credit(
            ledger.posting_account(organization, "payable"), bill.grand_total, memo, **partner
        )
    )
    bill.journal_entry = ledger.post_journal_entry(
        organization=organization,
        actor=actor,
        journal_code="PUR",
        entry_date=bill.bill_date,
        memo=memo,
        lines=entry_lines,
        source_type="supplier_bill",
        source_id=bill.pk,
    )
    if revaluations:
        stock.link_movements_to_entry(revaluations, bill.journal_entry)
    bill.price_variance_total = sum(
        (ln.variance_amount for ln in lines if ln.receipt_line_id), ZERO
    )
    bill.status = BillStatus.POSTED
    bill.posted_at = timezone.now()
    bill.payment_status = payment_status(bill.grand_total, ZERO, ZERO)
    bill.updated_by = actor
    bill.save()
    if bill.purchase_order_id:
        _maybe_close_po(bill.purchase_order)  # type: ignore[arg-type]
    for po_id in {ol.order_id for ol in order_lines.values()} - {bill.purchase_order_id}:
        _maybe_close_po(PurchaseOrder.objects.get(pk=po_id))
    _audit(
        organization,
        actor,
        "bill_posted",
        bill,
        total=str(bill.grand_total),
        **(
            {
                "variance_status": bill.variance_status,
                "price_variance": str(bill.price_variance_total),
                "variance_split": variance_split,
            }
            if variance_split
            else {}
        ),
    )
    emit_event(
        organization=organization,
        event_type="procurement.bill_posted",
        payload={
            "bill_id": bill.pk,
            "number": bill.number,
            "supplier_id": bill.supplier_id,
            "grand_total": bill.grand_total,
            "due_date": bill.due_date,
        },
    )
    return bill


# ------------------------------------------------------------------ supplier payments
@transaction.atomic
def record_supplier_payment(
    *, organization: Organization, actor: User, data: dict[str, Any]
) -> SupplierPayment:
    """Dr Accounts Payable / Cr the payment method's account, allocated to bills.

    v1: the allocations must add up to the payment amount (no unallocated advances).
    """
    supplier = _same_org(organization, data["supplier"], "supplier")
    method: PaymentMethod = _same_org(organization, data["payment_method"], "payment_method")
    if not method.is_active:
        raise ValidationFailed(
            field_errors={"payment_method": ["This payment method is inactive."]}
        )
    amount = quantize_money(to_decimal(data["amount"]))
    allocations = [a for a in data.get("allocations") or [] if to_decimal(a["amount"]) > 0]
    if amount <= 0:
        raise ValidationFailed(field_errors={"amount": ["Must be greater than zero."]})
    if not allocations:
        raise ValidationFailed(
            field_errors={"allocations": ["Allocate the payment to at least one bill."]}
        )
    alloc_total = sum((quantize_money(to_decimal(a["amount"])) for a in allocations), ZERO)
    if alloc_total != amount:
        raise ValidationFailed(
            field_errors={
                "allocations": [f"Allocations ({alloc_total}) must equal the amount ({amount})."]
            }
        )
    bill_ids = [getattr(a["bill"], "pk", a["bill"]) for a in allocations]
    if len(set(bill_ids)) != len(bill_ids):
        raise ValidationFailed(field_errors={"allocations": ["Each bill can appear once."]})
    bills = _lock_rows(SupplierBill, bill_ids)
    day = data.get("payment_date") or _today(organization)
    payment = SupplierPayment.objects.create(
        organization=organization,
        supplier=supplier,
        payment_method=method,
        amount=amount,
        payment_date=day,
        reference=data.get("reference", ""),
        notes=data.get("notes", ""),
        created_by=actor,
        updated_by=actor,
        number=next_document_number(
            organization=organization, doc_type="supplier_payment", prefix="SPAY", on_date=day
        ),
    )
    for a in allocations:
        bill = bills.get(getattr(a["bill"], "pk", a["bill"]))
        if bill is None or bill.organization_id != organization.pk:
            raise ValidationFailed(field_errors={"allocations": ["Bill not found."]})
        part = quantize_money(to_decimal(a["amount"]))
        if bill.supplier_id != supplier.pk or bill.status != BillStatus.POSTED:
            raise ValidationFailed(
                field_errors={"allocations": [f"{bill} is not a posted bill of this supplier."]}
            )
        if part > bill.amount_due:
            raise BusinessRuleViolation(
                f"{bill.number}: only {bill.amount_due} is due.",
                code="payment_exceeds_due",
                details={"bill": bill.number, "due": str(bill.amount_due)},
            )
        SupplierPaymentAllocation.objects.create(
            organization=organization,
            payment=payment,
            bill=bill,
            amount=part,
            created_by=actor,
            updated_by=actor,
        )
        bill.amount_paid += part
        bill.payment_status = payment_status(bill.grand_total, bill.amount_paid, bill.amount_paid)
        bill.save(update_fields=["amount_paid", "payment_status", "updated_at"])
    memo = f"Payment {payment.number} to {supplier.name}" + (
        f" ({payment.reference})" if payment.reference else ""
    )
    payment.journal_entry = ledger.post_journal_entry(
        organization=organization,
        actor=actor,
        journal_code="BNK",
        entry_date=day,
        memo=memo,
        lines=[
            ledger.debit(
                ledger.posting_account(organization, "payable"),
                amount,
                memo,
                partner_type="supplier",
                partner_id=supplier.pk,
            ),
            ledger.credit(method.default_account, amount, memo),
        ],
        source_type="supplier_payment",
        source_id=payment.pk,
    )
    payment.save(update_fields=["journal_entry"])
    _audit(organization, actor, "payment_recorded", payment, amount=str(amount))
    emit_event(
        organization=organization,
        event_type="procurement.payment_recorded",
        payload={"payment_id": payment.pk, "supplier_id": supplier.pk, "amount": amount},
    )
    return payment


def bill_lines_from_order(po: PurchaseOrder) -> list[dict[str, Any]]:
    """Everything received and not yet billed, plus unbilled expense lines, at order cost."""
    lines: list[dict[str, Any]] = []
    for rl in GoodsReceiptLine.objects.filter(
        receipt__purchase_order=po, receipt__status=ReceiptStatus.POSTED
    ).select_related("order_line"):
        open_qty = rl.quantity - rl.quantity_billed
        if open_qty > 0:
            lines.append(
                {"receipt_line": rl, "quantity": open_qty, "tax_rate": rl.order_line.tax_rate}
            )
    for ol in po.lines.filter(expense_account__isnull=False):
        open_qty = ol.quantity - ol.quantity_billed
        if open_qty > 0:
            lines.append({"order_line": ol, "quantity": open_qty, "tax_rate": ol.tax_rate})
    return lines


@transaction.atomic
def create_bill_from_order(
    *, organization: Organization, actor: User, order_id: Any, data: dict[str, Any]
) -> SupplierBill:
    po = _get(PurchaseOrder, organization, order_id, "Purchase order")
    if po.status not in (POStatus.CONFIRMED, POStatus.CLOSED):
        raise InvalidStateTransition("Only confirmed orders can be billed.")
    lines = bill_lines_from_order(po)
    if not lines:
        raise BusinessRuleViolation(
            "Nothing on this order is waiting to be billed. Receive the goods first.",
            code="nothing_to_bill",
        )
    return save_bill(
        organization=organization,
        actor=actor,
        data={**data, "supplier": po.supplier, "purchase_order": po, "lines": lines},
    )


# ------------------------------------------------------------------ purchase requests
def _pr_audit(
    organization: Organization,
    actor: User | None,
    action: str,
    pr: PurchaseRequest,
    actor_type: str = "user",
    **changes: Any,
) -> None:
    record(
        organization=organization,
        actor=actor,
        action=f"procurement.{action}",
        entity_type="purchaserequest",
        entity_id=pr.pk,
        entity_label=pr.number,
        changes=changes,
        actor_type=actor_type,
    )


@transaction.atomic
def save_purchase_request(
    *,
    organization: Organization,
    actor: User | None,
    data: dict[str, Any],
    request_id: Any = None,
    source: str = "manual",
    actor_type: str = "user",
) -> PurchaseRequest:
    lines = data.get("lines") or []
    if not lines:
        raise ValidationFailed(field_errors={"lines": ["Add at least one line."]})
    if request_id:
        pr = _get(PurchaseRequest, organization, request_id, "Purchase request", lock=True)
        if pr.status != PRStatus.DRAFT:
            raise InvalidStateTransition(
                f"Only draft requests can be edited (this one is {pr.status})."
            )
        pr.lines.all().delete()
    else:
        pr = PurchaseRequest(
            organization=organization,
            created_by=actor,
            requested_by=actor,
            source=source,
            number=next_document_number(
                organization=organization,
                doc_type="purchase_request",
                prefix="PR",
                on_date=_today(organization),
            ),
        )
    pr.needed_by = data.get("needed_by")
    pr.justification = data.get("justification", "")
    pr.updated_by = actor
    pr.save()
    rows = []
    for i, raw in enumerate(lines, start=1):
        product: Product | None = _same_org(organization, raw.get("product"), "product")
        qty = quantize_unit(to_decimal(raw["quantity"]))
        cost = quantize_unit(to_decimal(raw.get("estimated_unit_cost") or 0))
        if qty <= 0:
            raise ValidationFailed(
                field_errors={f"lines[{i - 1}].quantity": ["Must be greater than zero."]}
            )
        if product is None and not raw.get("description"):
            raise ValidationFailed(
                field_errors={
                    f"lines[{i - 1}].description": ["Describe the item or pick a product."]
                }
            )
        if product is not None and not cost:
            cost = product.standard_cost
        rows.append(
            PurchaseRequestLine(
                organization=organization,
                request=pr,
                line_no=i,
                product=product,
                description=raw.get("description") or (product.name if product else ""),
                quantity=qty,
                estimated_unit_cost=cost,
                created_by=actor,
                updated_by=actor,
            )
        )
    PurchaseRequestLine.objects.bulk_create(rows)
    _pr_audit(organization, actor, "request_saved", pr, actor_type=actor_type, source=source)
    return pr


def request_total(pr: PurchaseRequest) -> Decimal:
    return sum(
        (quantize_money(ln.quantity * ln.estimated_unit_cost) for ln in pr.lines.all()), ZERO
    )


@transaction.atomic
def submit_purchase_request(
    *, organization: Organization, actor: User | None, request_id: Any, actor_type: str = "user"
) -> PurchaseRequest:
    pr = _get(PurchaseRequest, organization, request_id, "Purchase request", lock=True)
    if pr.status != PRStatus.DRAFT:
        raise InvalidStateTransition(
            f"Only draft requests can be submitted (this one is {pr.status})."
        )
    pr.status = PRStatus.SUBMITTED
    pr.updated_by = actor
    pr.save()
    _pr_audit(organization, actor, "request_submitted", pr, actor_type=actor_type)
    emit_event(
        organization=organization,
        event_type="procurement.purchase_request_submitted",
        payload={
            "purchase_request_id": pr.pk,
            "number": pr.number,
            "source": pr.source,
            "requested_by": pr.requested_by.full_name if pr.requested_by else "Automation",
            "needed_by": pr.needed_by,
            "justification": pr.justification,
            "estimated_total": request_total(pr),
            "lines": [
                {
                    "description": ln.description,
                    "quantity": ln.quantity,
                    "estimated_unit_cost": ln.estimated_unit_cost,
                }
                for ln in pr.lines.all()
            ],
            "approvers": users_with_permission(
                organization=organization, code="procurement.approve_purchase_request"
            ),
        },
    )
    return pr


@transaction.atomic
def decide_purchase_request(
    *, organization: Organization, actor: User, request_id: Any, approve: bool, comment: str = ""
) -> PurchaseRequest:
    pr = _get(PurchaseRequest, organization, request_id, "Purchase request", lock=True)
    if pr.status != PRStatus.SUBMITTED:
        raise InvalidStateTransition(
            f"Only submitted requests can be decided (this one is {pr.status})."
        )
    if not approve and not comment.strip():
        raise ValidationFailed(field_errors={"comment": ["Say why the request is rejected."]})
    pr.status = PRStatus.APPROVED if approve else PRStatus.REJECTED
    pr.approved_by = actor
    pr.decided_at = timezone.now()
    pr.decision_comment = comment
    pr.updated_by = actor
    pr.save()
    _pr_audit(
        organization,
        actor,
        "request_approved" if approve else "request_rejected",
        pr,
        comment=comment,
    )
    emit_event(
        organization=organization,
        event_type="procurement.purchase_request_decided",
        payload={
            "purchase_request_id": pr.pk,
            "number": pr.number,
            "decision": pr.status,
            "comment": comment,
            "decided_by": actor.full_name,
            "requested_by": (
                {"name": pr.requested_by.full_name, "email": pr.requested_by.email}
                if pr.requested_by
                else None
            ),
        },
    )
    return pr


@transaction.atomic
def create_order_from_requests(
    *, organization: Organization, actor: User, request_ids: list[Any], supplier: Supplier
) -> PurchaseOrder:
    """Combine approved requests into one draft PO (estimated costs become PO costs,
    editable before confirming). Only stocked or described product lines carry over;
    lines without a product need an expense account, so they're rejected here."""
    _same_org(organization, supplier, "supplier")
    reqs = _lock_rows(PurchaseRequest, list(request_ids))
    if len(reqs) != len(set(request_ids)) or any(
        r.organization_id != organization.pk for r in reqs.values()
    ):
        raise NotFound("Purchase request not found.")
    lines: list[dict[str, Any]] = []
    for pr in reqs.values():
        if pr.status != PRStatus.APPROVED:
            raise InvalidStateTransition(
                f"{pr.number} is {pr.status}; only approved requests can be ordered."
            )
        for ln in pr.lines.all():
            if ln.product is None:
                raise BusinessRuleViolation(
                    f"{pr.number} has a line without a product. Order it manually.",
                    code="request_line_without_product",
                )
            lines.append(
                {
                    "product": ln.product,
                    "quantity": ln.quantity,
                    "unit_cost": ln.estimated_unit_cost,
                    "description": ln.description,
                }
            )
    po = save_purchase_order(
        organization=organization,
        actor=actor,
        data={
            "supplier": supplier,
            "lines": lines,
            "notes": "From " + ", ".join(sorted(r.number for r in reqs.values())),
        },
    )
    for pr in reqs.values():
        pr.status = PRStatus.ORDERED
        pr.purchase_order = po
        pr.updated_by = actor
        pr.save()
        _pr_audit(organization, actor, "request_ordered", pr, purchase_order=str(po.pk))
    return po
