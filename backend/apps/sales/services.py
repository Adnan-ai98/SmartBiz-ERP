"""
Sales services. Each posting function is one transaction: lock the document,
lock the order lines it changes (in a fixed order), check quantities, move
stock, post exactly one journal entry, update the document.

Duplicate protection (SAL-10) is layered: the draft -> posted state check on
a locked row, the Idempotency-Key replay in the API, the one-entry-per-source
unique index in the ledger and the one-movement-per-source-line index in stock.
"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from django.db import transaction
from django.utils import timezone

from apps.audit.services import record
from apps.automation.services import emit_event
from apps.core.documents import line_amounts, payment_status
from apps.core.exceptions import (
    BusinessRuleViolation,
    InvalidStateTransition,
    NotFound,
    ValidationFailed,
)
from apps.core.money import ZERO, quantize_money, quantize_unit, to_decimal
from apps.crm.models import Customer
from apps.finance import services as ledger
from apps.finance.models import Account, PaymentMethod, TaxRate
from apps.inventory import services as stock
from apps.inventory.models import MovementType, Product, ProductType, Warehouse
from apps.organizations.services import next_document_number

from .models import (
    CreditNote,
    CreditNoteLine,
    CustomerInvoice,
    CustomerInvoiceLine,
    CustomerPayment,
    CustomerPaymentAllocation,
    Delivery,
    DeliveryLine,
    DocStatus,
    Quotation,
    QuotationLine,
    QuoteStatus,
    SalesOrder,
    SalesOrderLine,
    SalesReturn,
    SalesReturnLine,
    SOStatus,
)

if TYPE_CHECKING:
    from apps.accounts.models import User
    from apps.organizations.models import Organization


class AlreadyPosted(BusinessRuleViolation):
    code = "already_posted"
    default_message = "This document has already been posted."


class DeliveryExceedsOrder(BusinessRuleViolation):
    code = "delivery_exceeds_order"
    default_message = "The delivered quantity is more than is still open on the order."


class ReturnExceedsDelivery(BusinessRuleViolation):
    code = "return_exceeds_delivery"
    default_message = "The returned quantity is more than was delivered and not yet returned."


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


def _lock_rows(model: Any, ids: list[Any]) -> dict[Any, Any]:
    rows = list(model.objects.select_for_update().filter(pk__in=ids).order_by("pk"))
    return {r.pk: r for r in rows}


def _today(organization: Organization) -> dt.date:
    return ledger._today(organization)


def _require_draft(doc: Any) -> None:
    if doc.status != DocStatus.DRAFT:
        if doc.status == DocStatus.POSTED:
            raise AlreadyPosted(details={"number": doc.number})
        raise InvalidStateTransition(f"This document is {doc.status}.")


def _audit(
    organization: Organization, actor: User | None, action: str, obj: Any, **changes: Any
) -> None:
    record(
        organization=organization,
        actor=actor,
        action=f"sales.{action}",
        entity_type=obj._meta.model_name,
        entity_id=obj.pk,
        entity_label=str(obj),
        changes=changes,
    )


def _output_tax_account(organization: Organization, rate: TaxRate | None) -> Account:
    if rate is not None and rate.sales_tax_account_id:
        return rate.sales_tax_account  # type: ignore[return-value]
    return ledger.posting_account(organization, "output_tax")


def _revenue_account(organization: Organization, product: Product | None) -> Account:
    is_stock = product is not None and product.product_type == ProductType.STOCK
    return ledger.posting_account(organization, "sales_revenue" if is_stock else "service_revenue")


def _partner(customer_id: Any) -> dict[str, Any]:
    return {"partner_type": "customer", "partner_id": customer_id}


def invoiceable_quantity(line: SalesOrderLine) -> Decimal:
    """Most that can still be invoiced on an order line (decision D12, approved 2026-12-04).

    Stock lines: delivered (net of customer returns) minus already invoiced (net of credit
    notes), so undelivered goods and already-invoiced quantities can never be billed.
    Service / non-stock lines keep their existing rule: ordered minus invoiced.
    """
    if line.is_stock:
        return line.quantity_delivered - line.quantity_returned - line.quantity_invoiced
    return line.quantity - line.quantity_invoiced


def _exceeds_invoiceable(
    line_no: int, ol: SalesOrderLine, available: Decimal
) -> BusinessRuleViolation:
    left = max(available, ZERO).normalize()
    if ol.is_stock:
        return BusinessRuleViolation(
            f"Line {line_no}: only {left:f} delivered and not yet invoiced. "
            "Stock items can be invoiced only after delivery.",
            code="invoice_exceeds_delivery",
            details={
                "line_no": line_no,
                "invoiceable": str(available),
                "delivered": str(ol.quantity_delivered - ol.quantity_returned),
                "invoiced": str(ol.quantity_invoiced),
            },
        )
    return BusinessRuleViolation(
        f"Line {line_no}: only {left:f} left to invoice.",
        code="invoice_exceeds_order",
        details={"line_no": line_no, "invoiceable": str(available)},
    )


def _stock_line_without_delivery(line_no: int) -> BusinessRuleViolation:
    return BusinessRuleViolation(
        f"Line {line_no}: a stock product can be invoiced only against a delivered sales order line.",
        code="stock_invoice_requires_delivery",
        details={"line_no": line_no},
    )


def _maybe_close_order(order: SalesOrder) -> None:
    if order.status != SOStatus.CONFIRMED:
        return
    lines = list(order.lines.all())
    delivered = all(not ln.is_stock or ln.quantity_delivered >= ln.quantity for ln in lines)
    invoiced = all(
        invoiceable_quantity(ln) <= 0 and (ln.is_stock or ln.quantity_invoiced >= ln.quantity)
        for ln in lines
    )
    if delivered and invoiced:
        order.status = SOStatus.CLOSED
        order.save(update_fields=["status", "updated_at"])


# ------------------------------------------------------------------ sales orders
def _line_values(
    organization: Organization, raw: dict[str, Any], price_field: str = "unit_price"
) -> dict[str, Any]:
    product: Product | None = _same_org(organization, raw.get("product"), "product")
    rate: TaxRate | None = _same_org(organization, raw.get("tax_rate"), "tax_rate")
    if product is not None and not product.is_active:
        raise ValidationFailed(field_errors={"product": [f"{product.sku} is archived."]})
    if product is None and not raw.get("description"):
        raise ValidationFailed(
            field_errors={"lines": ["A line without a product needs a description."]}
        )
    qty = quantize_unit(to_decimal(raw["quantity"]))
    default_price = product.sale_price if product is not None else ZERO
    price = quantize_unit(
        to_decimal(
            raw.get(price_field, default_price)
            if raw.get(price_field) not in (None, "")
            else default_price
        )
    )
    if qty <= 0:
        raise ValidationFailed(field_errors={"quantity": ["Must be greater than zero."]})
    if price < 0:
        raise ValidationFailed(field_errors={price_field: ["Cannot be negative."]})
    if rate is None and "tax_rate" not in raw and product is not None:
        rate = product.default_tax_rate
    pct = rate.rate if rate is not None else ZERO
    sub, tax, tot = line_amounts(qty, price, pct)
    return {
        "product": product,
        "tax_rate": rate,
        "tax_percent": pct,
        "description": raw.get("description") or (product.name if product else ""),
        "quantity": qty,
        price_field: price,
        "subtotal": sub,
        "tax_amount": tax,
        "total": tot,
    }


@transaction.atomic
def save_sales_order(
    *, organization: Organization, actor: User, data: dict[str, Any], order_id: Any = None
) -> SalesOrder:
    raw_lines = data.get("lines") or []
    if not raw_lines:
        raise ValidationFailed(field_errors={"lines": ["Add at least one line."]})
    customer: Customer = _same_org(organization, data["customer"], "customer")
    warehouse = _same_org(
        organization,
        data.get("warehouse") or Warehouse.objects.get(organization=organization, is_default=True),
        "warehouse",
    )
    if order_id:
        so = _get(SalesOrder, organization, order_id, "Sales order", lock=True)
        if so.status != SOStatus.DRAFT:
            raise InvalidStateTransition("Only draft orders can be edited.")
        so.lines.all().delete()
    else:
        so = SalesOrder(organization=organization, created_by=actor, salesperson=actor)
    so.customer, so.warehouse = customer, warehouse
    so.order_date = data.get("order_date") or _today(organization)
    so.expected_delivery_date = data.get("expected_delivery_date")
    so.customer_reference = data.get("customer_reference", "")
    so.notes = data.get("notes", "")
    so.updated_by = actor
    values = [_line_values(organization, raw) for raw in raw_lines]
    so.subtotal = sum((v["subtotal"] for v in values), ZERO)
    so.tax_total = sum((v["tax_amount"] for v in values), ZERO)
    so.grand_total = so.subtotal + so.tax_total
    so.save()
    SalesOrderLine.objects.bulk_create(
        [
            SalesOrderLine(
                organization=organization,
                order=so,
                line_no=i,
                created_by=actor,
                updated_by=actor,
                is_stock=v["product"] is not None
                and v["product"].product_type == ProductType.STOCK,
                **v,
            )
            for i, v in enumerate(values, start=1)
        ]
    )
    _audit(organization, actor, "order_saved", so, total=str(so.grand_total))
    return so


@transaction.atomic
def confirm_sales_order(*, organization: Organization, actor: User, order_id: Any) -> SalesOrder:
    so = _get(SalesOrder, organization, order_id, "Sales order", lock=True)
    if so.status != SOStatus.DRAFT:
        raise InvalidStateTransition(
            f"Only draft orders can be confirmed (this one is {so.status})."
        )
    if not so.customer.is_active:
        raise BusinessRuleViolation("The customer is archived.", code="customer_inactive")
    so.number = next_document_number(
        organization=organization, doc_type="sales_order", prefix="SO", on_date=so.order_date
    )
    so.status = SOStatus.CONFIRMED
    so.confirmed_at = timezone.now()
    so.updated_by = actor
    so.save()
    _audit(organization, actor, "order_confirmed", so)
    emit_event(
        organization=organization,
        event_type="sales.order_confirmed",
        payload={
            "sales_order_id": so.pk,
            "number": so.number,
            "order_date": so.order_date,
            "customer_id": so.customer_id,
            "customer": {
                "id": so.customer_id,
                "name": so.customer.name,
                "email": so.customer.email,
            },
            "grand_total": so.grand_total,
            "lines": [
                {
                    "sku": ln.product.sku if ln.product else "",
                    "name": ln.description,
                    "quantity": ln.quantity,
                    "line_total": ln.total,
                }
                for ln in so.lines.select_related("product")
            ],
        },
    )
    return so


@transaction.atomic
def cancel_sales_order(*, organization: Organization, actor: User, order_id: Any) -> SalesOrder:
    so = _get(SalesOrder, organization, order_id, "Sales order", lock=True)
    if so.status not in (SOStatus.DRAFT, SOStatus.CONFIRMED):
        raise InvalidStateTransition(f"A {so.status} order can't be cancelled.")
    if (
        so.lines.filter(quantity_delivered__gt=0).exists()
        or so.lines.filter(quantity_invoiced__gt=0).exists()
    ):
        raise BusinessRuleViolation(
            "This order already has deliveries or invoices.", code="order_in_progress"
        )
    so.status = SOStatus.CANCELLED
    so.updated_by = actor
    so.save()
    _audit(organization, actor, "order_cancelled", so)
    return so


# ------------------------------------------------------------------ deliveries
@transaction.atomic
def create_delivery(
    *, organization: Organization, actor: User, order_id: Any, data: dict[str, Any]
) -> Delivery:
    so = _get(SalesOrder, organization, order_id, "Sales order")
    if so.status != SOStatus.CONFIRMED:
        raise InvalidStateTransition("Only confirmed orders can be delivered.")
    lines = [ln for ln in data.get("lines") or [] if to_decimal(ln["quantity"]) > 0]
    if not lines:
        raise ValidationFailed(field_errors={"lines": ["Enter a quantity for at least one line."]})
    warehouse = _same_org(organization, data.get("warehouse") or so.warehouse, "warehouse")
    delivery = Delivery.objects.create(
        organization=organization,
        sales_order=so,
        warehouse=warehouse,
        delivery_date=data.get("delivery_date") or _today(organization),
        notes=data.get("notes", ""),
        created_by=actor,
        updated_by=actor,
    )
    for raw in lines:
        ol = raw["order_line"]
        ol = ol if isinstance(ol, SalesOrderLine) else SalesOrderLine.objects.filter(pk=ol).first()
        if ol is None or ol.order_id != so.pk:
            raise ValidationFailed(
                field_errors={"lines": ["A line does not belong to this order."]}
            )
        if not ol.is_stock:
            raise ValidationFailed(
                field_errors={"lines": [f"Line {ol.line_no} is not a stocked item."]}
            )
        DeliveryLine.objects.create(
            organization=organization,
            delivery=delivery,
            order_line=ol,
            product=ol.product,
            quantity=quantize_unit(to_decimal(raw["quantity"])),
            created_by=actor,
            updated_by=actor,
        )
    return delivery


@transaction.atomic
def post_delivery(*, organization: Organization, actor: User, delivery_id: Any) -> Delivery:
    """Issue stock at the current average cost and post Dr COGS / Cr Inventory for this delivery only."""
    delivery = _get(Delivery, organization, delivery_id, "Delivery", lock=True)
    _require_draft(delivery)
    dlines = list(delivery.lines.select_related("product"))
    order_lines = _lock_rows(SalesOrderLine, [dl.order_line_id for dl in dlines])
    movements = []
    for dl in dlines:
        ol = order_lines[dl.order_line_id]
        open_qty = ol.quantity - ol.quantity_delivered
        if dl.quantity > open_qty:
            raise DeliveryExceedsOrder(
                f"Line {ol.line_no}: only {open_qty.normalize():f} still to deliver.",
                details={
                    "order_line_id": str(ol.pk),
                    "open": str(open_qty),
                    "requested": str(dl.quantity),
                },
            )
        mv = stock.issue_stock(
            organization=organization,
            actor=actor,
            product=dl.product,
            warehouse=delivery.warehouse,
            quantity=dl.quantity,
            movement_date=delivery.delivery_date,
            source_type="delivery",
            source_id=delivery.pk,
            source_line_id=dl.pk,
        )
        movements.append(mv)
        dl.unit_cost, dl.cost_total = mv.unit_cost, -mv.total_cost
        dl.save(update_fields=["unit_cost", "cost_total", "updated_at"])
        ol.quantity_delivered += dl.quantity
        ol.save(update_fields=["quantity_delivered", "updated_at"])
    cost = sum((dl.cost_total for dl in dlines), ZERO)
    delivery.number = next_document_number(
        organization=organization, doc_type="delivery", prefix="DN", on_date=delivery.delivery_date
    )
    if cost:
        memo = f"Delivery {delivery.number} ({delivery.sales_order.number})"
        delivery.journal_entry = ledger.post_journal_entry(
            organization=organization,
            actor=actor,
            journal_code="STK",
            entry_date=delivery.delivery_date,
            memo=memo,
            lines=[
                ledger.debit(ledger.posting_account(organization, "cogs"), cost, memo),
                ledger.credit(ledger.posting_account(organization, "inventory"), cost, memo),
            ],
            source_type="delivery",
            source_id=delivery.pk,
        )
        stock.link_movements_to_entry(movements, delivery.journal_entry)
    delivery.cost_total = cost
    delivery.status = DocStatus.POSTED
    delivery.posted_at = timezone.now()
    delivery.updated_by = actor
    delivery.save()
    _maybe_close_order(delivery.sales_order)
    _audit(organization, actor, "delivery_completed", delivery, cost=str(cost))
    emit_event(
        organization=organization,
        event_type="sales.delivery_completed",
        payload={
            "delivery_id": delivery.pk,
            "number": delivery.number,
            "sales_order_id": delivery.sales_order_id,
            "cost": cost,
        },
    )
    return delivery


# ------------------------------------------------------------------ invoices
@transaction.atomic
def save_invoice(
    *, organization: Organization, actor: User, data: dict[str, Any], invoice_id: Any = None
) -> CustomerInvoice:
    customer: Customer = _same_org(organization, data["customer"], "customer")
    so: SalesOrder | None = _same_org(organization, data.get("sales_order"), "sales_order")
    if so is not None and so.customer_id != customer.pk:
        raise ValidationFailed(
            field_errors={"sales_order": ["The order belongs to another customer."]}
        )
    raw_lines = data.get("lines") or []
    if not raw_lines:
        raise ValidationFailed(field_errors={"lines": ["Add at least one line."]})
    if invoice_id:
        inv = _get(CustomerInvoice, organization, invoice_id, "Invoice", lock=True)
        _require_draft(inv)
        inv.lines.all().delete()
    else:
        inv = CustomerInvoice(organization=organization, created_by=actor)
    inv.customer, inv.sales_order = customer, so
    inv.invoice_date = data.get("invoice_date") or _today(organization)
    inv.due_date = data.get("due_date") or inv.invoice_date + dt.timedelta(
        days=customer.payment_terms_days
    )
    inv.customer_reference = data.get("customer_reference", "")
    inv.notes = data.get("notes", "")
    inv.updated_by = actor
    inv.save()
    sub_total = tax_total = ZERO
    for i, raw in enumerate(raw_lines, start=1):
        ol: SalesOrderLine | None = _same_org(organization, raw.get("order_line"), "order_line")
        if ol is not None:
            if so is None or ol.order_id != so.pk:
                raise ValidationFailed(
                    field_errors={
                        "lines": [f"Line {i}: the order line is not on this invoice's order."]
                    }
                )
            raw = {
                "product": ol.product,
                "description": raw.get("description") or ol.description,
                "tax_rate": raw.get("tax_rate", ol.tax_rate),
                "quantity": raw["quantity"],
                "unit_price": raw.get("unit_price")
                if raw.get("unit_price") not in (None, "")
                else ol.unit_price,
            }
        v = _line_values(organization, raw)
        # D12: checked again under row locks at posting; this gives early, field-level feedback.
        if ol is not None:
            available = invoiceable_quantity(ol)
            if v["quantity"] > available:
                err = _exceeds_invoiceable(i, ol, available)
                raise ValidationFailed(
                    err.message,
                    code=err.code,
                    details=err.details,
                    field_errors={"lines": [err.message]},
                )
        elif v["product"] is not None and v["product"].product_type == ProductType.STOCK:
            err = _stock_line_without_delivery(i)
            raise ValidationFailed(
                err.message,
                code=err.code,
                details=err.details,
                field_errors={"lines": [err.message]},
            )
        CustomerInvoiceLine.objects.create(
            organization=organization,
            invoice=inv,
            line_no=i,
            order_line=ol,
            created_by=actor,
            updated_by=actor,
            **v,
        )
        sub_total += v["subtotal"]
        tax_total += v["tax_amount"]
    inv.subtotal, inv.tax_total, inv.grand_total = sub_total, tax_total, sub_total + tax_total
    inv.save(update_fields=["subtotal", "tax_total", "grand_total"])
    _audit(organization, actor, "invoice_saved", inv, total=str(inv.grand_total))
    return inv


def draft_invoice_lines_from_order(order: SalesOrder) -> list[dict[str, Any]]:
    """Lines for everything currently invoiceable on the order (used by 'Invoice order')."""
    return [
        {"order_line": ln, "quantity": invoiceable_quantity(ln)}
        for ln in order.lines.all()
        if invoiceable_quantity(ln) > 0
    ]


@transaction.atomic
def post_invoice(*, organization: Organization, actor: User, invoice_id: Any) -> CustomerInvoice:
    """Dr Accounts Receivable / Cr Revenue, Cr Tax Payable. Never touches stock or COGS (SAL-05)."""
    inv = _get(CustomerInvoice, organization, invoice_id, "Invoice", lock=True)
    _require_draft(inv)
    if not inv.customer.is_active:
        raise BusinessRuleViolation("The customer is archived.", code="customer_inactive")
    lines = list(inv.lines.select_related("product", "tax_rate"))
    order_lines = _lock_rows(SalesOrderLine, [ln.order_line_id for ln in lines if ln.order_line_id])
    credits: dict[Any, Decimal] = defaultdict(lambda: ZERO)
    accounts: dict[Any, Account] = {}
    for ln in lines:
        if ln.order_line_id:
            ol = order_lines[ln.order_line_id]
            available = invoiceable_quantity(ol)
            if ln.quantity > available:
                raise _exceeds_invoiceable(ln.line_no, ol, available)
            ol.quantity_invoiced += ln.quantity
            ol.save(update_fields=["quantity_invoiced", "updated_at"])
        elif ln.product is not None and ln.product.product_type == ProductType.STOCK:
            raise _stock_line_without_delivery(ln.line_no)
        rev = _revenue_account(organization, ln.product)
        credits[rev.pk] += ln.subtotal
        accounts[rev.pk] = rev
        if ln.tax_amount:
            tax_acc = _output_tax_account(organization, ln.tax_rate)
            credits[tax_acc.pk] += ln.tax_amount
            accounts[tax_acc.pk] = tax_acc
    if inv.grand_total <= 0:
        raise ValidationFailed("An invoice must have a positive total.")
    inv.number = next_document_number(
        organization=organization,
        doc_type="customer_invoice",
        prefix="INV",
        on_date=inv.invoice_date,
    )
    memo = f"Invoice {inv.number} {inv.customer.name}"
    entry_lines = [
        ledger.debit(
            ledger.posting_account(organization, "receivable"),
            inv.grand_total,
            memo,
            **_partner(inv.customer_id),
        )
    ]
    entry_lines += [ledger.credit(accounts[k], v, memo) for k, v in credits.items() if v]
    inv.journal_entry = ledger.post_journal_entry(
        organization=organization,
        actor=actor,
        journal_code="SAL",
        entry_date=inv.invoice_date,
        memo=memo,
        lines=entry_lines,
        source_type="customer_invoice",
        source_id=inv.pk,
    )
    inv.status = DocStatus.POSTED
    inv.posted_at = timezone.now()
    inv.updated_by = actor
    inv.save()
    if inv.sales_order_id:
        _maybe_close_order(inv.sales_order)  # type: ignore[arg-type]
    _audit(organization, actor, "invoice_posted", inv, total=str(inv.grand_total))
    emit_event(
        organization=organization,
        event_type="sales.invoice_posted",
        payload={
            "invoice_id": inv.pk,
            "number": inv.number,
            "customer_id": inv.customer_id,
            "grand_total": inv.grand_total,
            "due_date": inv.due_date,
        },
    )
    return inv


# ------------------------------------------------------------------ customer payments
@transaction.atomic
def record_customer_payment(
    *, organization: Organization, actor: User, data: dict[str, Any]
) -> CustomerPayment:
    """Dr the payment method's account / Cr Accounts Receivable, allocated to invoices (sum must match)."""
    customer: Customer = _same_org(organization, data["customer"], "customer")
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
            field_errors={"allocations": ["Allocate the payment to at least one invoice."]}
        )
    alloc_total = sum((quantize_money(to_decimal(a["amount"])) for a in allocations), ZERO)
    if alloc_total != amount:
        raise ValidationFailed(
            field_errors={
                "allocations": [f"Allocations ({alloc_total}) must equal the amount ({amount})."]
            }
        )
    ids = [getattr(a["invoice"], "pk", a["invoice"]) for a in allocations]
    if len(set(ids)) != len(ids):
        raise ValidationFailed(field_errors={"allocations": ["Each invoice can appear once."]})
    invoices = _lock_rows(CustomerInvoice, ids)
    day = data.get("payment_date") or _today(organization)
    payment = CustomerPayment.objects.create(
        organization=organization,
        customer=customer,
        payment_method=method,
        amount=amount,
        payment_date=day,
        reference=data.get("reference", ""),
        notes=data.get("notes", ""),
        created_by=actor,
        updated_by=actor,
        number=next_document_number(
            organization=organization, doc_type="customer_payment", prefix="RCT", on_date=day
        ),
    )
    for a in allocations:
        inv = invoices.get(getattr(a["invoice"], "pk", a["invoice"]))
        if inv is None or inv.organization_id != organization.pk:
            raise ValidationFailed(field_errors={"allocations": ["Invoice not found."]})
        part = quantize_money(to_decimal(a["amount"]))
        if inv.customer_id != customer.pk or inv.status != DocStatus.POSTED:
            raise ValidationFailed(
                field_errors={"allocations": [f"{inv} is not a posted invoice of this customer."]}
            )
        if part > inv.amount_due:
            raise BusinessRuleViolation(
                f"{inv.number}: only {inv.amount_due} is due.",
                code="payment_exceeds_due",
                details={"invoice": inv.number, "due": str(inv.amount_due)},
            )
        CustomerPaymentAllocation.objects.create(
            organization=organization,
            payment=payment,
            invoice=inv,
            amount=part,
            created_by=actor,
            updated_by=actor,
        )
        inv.amount_paid += part
        inv.payment_status = payment_status(
            inv.grand_total, inv.amount_paid + inv.amount_credited, inv.amount_paid
        )
        inv.save(update_fields=["amount_paid", "payment_status", "updated_at"])
    memo = f"Receipt {payment.number} from {customer.name}" + (
        f" ({payment.reference})" if payment.reference else ""
    )
    payment.journal_entry = ledger.post_journal_entry(
        organization=organization,
        actor=actor,
        journal_code="BNK",
        entry_date=day,
        memo=memo,
        lines=[
            ledger.debit(method.default_account, amount, memo),
            ledger.credit(
                ledger.posting_account(organization, "receivable"),
                amount,
                memo,
                **_partner(customer.pk),
            ),
        ],
        source_type="customer_payment",
        source_id=payment.pk,
    )
    payment.save(update_fields=["journal_entry"])
    _audit(organization, actor, "payment_recorded", payment, amount=str(amount))
    emit_event(
        organization=organization,
        event_type="sales.payment_received",
        payload={"payment_id": payment.pk, "customer_id": customer.pk, "amount": amount},
    )
    return payment


# ------------------------------------------------------------------ returns (goods)
@transaction.atomic
def create_return(
    *, organization: Organization, actor: User, delivery_id: Any, data: dict[str, Any]
) -> SalesReturn:
    delivery = _get(Delivery, organization, delivery_id, "Delivery")
    if delivery.status != DocStatus.POSTED:
        raise InvalidStateTransition("Only completed deliveries can be returned.")
    if not (data.get("reason") or "").strip():
        raise ValidationFailed(field_errors={"reason": ["Give a reason for the return."]})
    lines = [ln for ln in data.get("lines") or [] if to_decimal(ln["quantity"]) > 0]
    if not lines:
        raise ValidationFailed(field_errors={"lines": ["Enter a quantity for at least one line."]})
    ret = SalesReturn.objects.create(
        organization=organization,
        sales_order=delivery.sales_order,
        delivery=delivery,
        warehouse=_same_org(organization, data.get("warehouse") or delivery.warehouse, "warehouse"),
        return_date=data.get("return_date") or _today(organization),
        reason=data["reason"],
        created_by=actor,
        updated_by=actor,
    )
    for raw in lines:
        dl = raw["delivery_line"]
        dl = dl if isinstance(dl, DeliveryLine) else DeliveryLine.objects.filter(pk=dl).first()
        if dl is None or dl.delivery_id != delivery.pk:
            raise ValidationFailed(
                field_errors={"lines": ["A line does not belong to this delivery."]}
            )
        SalesReturnLine.objects.create(
            organization=organization,
            sales_return=ret,
            delivery_line=dl,
            product=dl.product,
            quantity=quantize_unit(to_decimal(raw["quantity"])),
            unit_cost=dl.unit_cost,
            created_by=actor,
            updated_by=actor,
        )
    return ret


@transaction.atomic
def post_return(*, organization: Organization, actor: User, return_id: Any) -> SalesReturn:
    """Stock back in at its original issue cost; Dr Inventory / Cr COGS (SAL-09)."""
    ret = _get(SalesReturn, organization, return_id, "Sales return", lock=True)
    _require_draft(ret)
    rlines = list(ret.lines.select_related("product"))
    dlines = _lock_rows(DeliveryLine, [rl.delivery_line_id for rl in rlines])
    olines = _lock_rows(SalesOrderLine, [dl.order_line_id for dl in dlines.values()])
    movements = []
    for rl in rlines:
        dl = dlines[rl.delivery_line_id]
        remaining = dl.quantity - dl.quantity_returned
        if rl.quantity > remaining:
            raise ReturnExceedsDelivery(
                f"Only {remaining.normalize():f} of {dl.product.sku} can still be returned.",
                details={"delivery_line_id": str(dl.pk), "returnable": str(remaining)},
            )
        value = (
            dl.cost_total - dl.value_returned
            if rl.quantity == remaining
            else quantize_money(rl.quantity * dl.unit_cost)
        )
        mv = stock.receive_stock(
            organization=organization,
            actor=actor,
            product=rl.product,
            warehouse=ret.warehouse,
            quantity=rl.quantity,
            unit_cost=dl.unit_cost,
            total_cost=value,
            movement_date=ret.return_date,
            movement_type=MovementType.RETURN_IN,
            source_type="sales_return",
            source_id=ret.pk,
            source_line_id=rl.pk,
        )
        movements.append(mv)
        rl.unit_cost, rl.value = dl.unit_cost, value
        rl.save(update_fields=["unit_cost", "value", "updated_at"])
        dl.quantity_returned += rl.quantity
        dl.value_returned += value
        dl.save(update_fields=["quantity_returned", "value_returned", "updated_at"])
        ol = olines[dl.order_line_id]
        ol.quantity_returned += rl.quantity
        ol.save(update_fields=["quantity_returned", "updated_at"])
    total = sum((rl.value for rl in rlines), ZERO)
    ret.number = next_document_number(
        organization=organization, doc_type="sales_return", prefix="RET", on_date=ret.return_date
    )
    if total:
        memo = f"Sales return {ret.number} ({ret.delivery.number}): {ret.reason}"
        ret.journal_entry = ledger.post_journal_entry(
            organization=organization,
            actor=actor,
            journal_code="STK",
            entry_date=ret.return_date,
            memo=memo,
            lines=[
                ledger.debit(ledger.posting_account(organization, "inventory"), total, memo),
                ledger.credit(ledger.posting_account(organization, "cogs"), total, memo),
            ],
            source_type="sales_return",
            source_id=ret.pk,
        )
        stock.link_movements_to_entry(movements, ret.journal_entry)
    ret.value_total = total
    ret.status = DocStatus.POSTED
    ret.posted_at = timezone.now()
    ret.updated_by = actor
    ret.save()
    _audit(organization, actor, "return_received", ret, value=str(total))
    emit_event(
        organization=organization,
        event_type="sales.return_received",
        payload={"return_id": ret.pk, "number": ret.number, "sales_order_id": ret.sales_order_id},
    )
    return ret


# ------------------------------------------------------------------ credit notes (money)
@transaction.atomic
def create_credit_note(
    *, organization: Organization, actor: User, invoice_id: Any, data: dict[str, Any]
) -> CreditNote:
    inv = _get(CustomerInvoice, organization, invoice_id, "Invoice")
    if inv.status != DocStatus.POSTED:
        raise InvalidStateTransition("Only posted invoices can be credited.")
    if not (data.get("reason") or "").strip():
        raise ValidationFailed(field_errors={"reason": ["Give a reason for the credit note."]})
    lines = [ln for ln in data.get("lines") or [] if to_decimal(ln["quantity"]) > 0]
    if not lines:
        raise ValidationFailed(field_errors={"lines": ["Enter a quantity for at least one line."]})
    cn = CreditNote.objects.create(
        organization=organization,
        invoice=inv,
        customer=inv.customer,
        credit_date=data.get("credit_date") or _today(organization),
        reason=data["reason"],
        created_by=actor,
        updated_by=actor,
    )
    sub_total = tax_total = ZERO
    for raw in lines:
        il = raw["invoice_line"]
        il = (
            il
            if isinstance(il, CustomerInvoiceLine)
            else CustomerInvoiceLine.objects.filter(pk=il).first()
        )
        if il is None or il.invoice_id != inv.pk:
            raise ValidationFailed(
                field_errors={"lines": ["A line does not belong to this invoice."]}
            )
        qty = quantize_unit(to_decimal(raw["quantity"]))
        sub, tax, tot = line_amounts(qty, il.unit_price, il.tax_percent)
        CreditNoteLine.objects.create(
            organization=organization,
            credit_note=cn,
            invoice_line=il,
            quantity=qty,
            unit_price=il.unit_price,
            tax_percent=il.tax_percent,
            subtotal=sub,
            tax_amount=tax,
            total=tot,
            created_by=actor,
            updated_by=actor,
        )
        sub_total += sub
        tax_total += tax
    cn.subtotal, cn.tax_total, cn.grand_total = sub_total, tax_total, sub_total + tax_total
    cn.save(update_fields=["subtotal", "tax_total", "grand_total"])
    return cn


@transaction.atomic
def post_credit_note(*, organization: Organization, actor: User, credit_note_id: Any) -> CreditNote:
    """Dr Revenue, Dr Tax Payable / Cr Accounts Receivable; reduces the invoice balance.

    Stock lines can be credited only for goods already returned (invoiced - still delivered),
    so revenue is never reversed for goods the customer keeps. v1 credits only up to the
    invoice's open balance (refunds of paid invoices come later).
    """
    cn = _get(CreditNote, organization, credit_note_id, "Credit note", lock=True)
    _require_draft(cn)
    inv = CustomerInvoice.objects.select_for_update().get(pk=cn.invoice_id)
    clines = list(cn.lines.all())
    ilines = _lock_rows(CustomerInvoiceLine, [cl.invoice_line_id for cl in clines])
    olines = _lock_rows(
        SalesOrderLine, [il.order_line_id for il in ilines.values() if il.order_line_id]
    )
    debits: dict[Any, Decimal] = defaultdict(lambda: ZERO)
    accounts: dict[Any, Account] = {}
    for cl in clines:
        il = ilines[cl.invoice_line_id]
        if cl.quantity > il.quantity - il.quantity_credited:
            raise BusinessRuleViolation(
                f"Line {il.line_no}: more than invoiced and not yet credited.",
                code="credit_exceeds_invoice",
                details={"creditable": str(il.quantity - il.quantity_credited)},
            )
        if il.order_line_id:
            ol = olines[il.order_line_id]
            if ol.is_stock:
                creditable = ol.quantity_invoiced - (ol.quantity_delivered - ol.quantity_returned)
                if cl.quantity > creditable:
                    raise BusinessRuleViolation(
                        f"Line {il.line_no}: receive the returned goods first (only {max(creditable, ZERO).normalize():f} returned and not yet credited).",
                        code="credit_exceeds_return",
                        details={"creditable": str(max(creditable, ZERO))},
                    )
            ol.quantity_invoiced -= cl.quantity
            ol.save(update_fields=["quantity_invoiced", "updated_at"])
        il.quantity_credited += cl.quantity
        il.save(update_fields=["quantity_credited", "updated_at"])
        rev = _revenue_account(organization, il.product)
        debits[rev.pk] += cl.subtotal
        accounts[rev.pk] = rev
        if cl.tax_amount:
            tax_acc = _output_tax_account(organization, il.tax_rate)
            debits[tax_acc.pk] += cl.tax_amount
            accounts[tax_acc.pk] = tax_acc
    if cn.grand_total > inv.amount_due:
        raise BusinessRuleViolation(
            f"The invoice has only {inv.amount_due} open; refunds are not supported yet.",
            code="credit_exceeds_balance",
            details={"due": str(inv.amount_due)},
        )
    cn.number = next_document_number(
        organization=organization, doc_type="credit_note", prefix="CN", on_date=cn.credit_date
    )
    memo = f"Credit note {cn.number} for {inv.number}: {cn.reason}"
    entry_lines = [ledger.debit(accounts[k], v, memo) for k, v in debits.items() if v]
    entry_lines.append(
        ledger.credit(
            ledger.posting_account(organization, "receivable"),
            cn.grand_total,
            memo,
            **_partner(cn.customer_id),
        )
    )
    cn.journal_entry = ledger.post_journal_entry(
        organization=organization,
        actor=actor,
        journal_code="SAL",
        entry_date=cn.credit_date,
        memo=memo,
        lines=entry_lines,
        source_type="credit_note",
        source_id=cn.pk,
    )
    cn.status = DocStatus.POSTED
    cn.posted_at = timezone.now()
    cn.updated_by = actor
    cn.save()
    inv.amount_credited += cn.grand_total
    inv.payment_status = payment_status(
        inv.grand_total, inv.amount_paid + inv.amount_credited, inv.amount_paid
    )
    inv.save(update_fields=["amount_credited", "payment_status", "updated_at"])
    _audit(
        organization, actor, "credit_note_posted", cn, total=str(cn.grand_total), invoice=inv.number
    )
    return cn


@transaction.atomic
def delete_draft(*, organization: Organization, actor: User, model: Any, pk: Any) -> None:
    doc = _get(model, organization, pk, model._meta.verbose_name.capitalize(), lock=True)
    if doc.status != DocStatus.DRAFT:
        raise InvalidStateTransition("Only drafts can be deleted.")
    _audit(organization, actor, f"{model._meta.model_name}_draft_deleted", doc)
    doc.delete()


@transaction.atomic
def create_invoice_from_order(
    *, organization: Organization, actor: User, order_id: Any, data: dict[str, Any]
) -> CustomerInvoice:
    """Draft an invoice for everything invoiceable now (delivered stock, uninvoiced services)."""
    so = _get(SalesOrder, organization, order_id, "Sales order")
    if so.status not in (SOStatus.CONFIRMED, SOStatus.CLOSED):
        raise InvalidStateTransition("Only confirmed orders can be invoiced.")
    lines = draft_invoice_lines_from_order(so)
    if not lines:
        raise BusinessRuleViolation(
            "Nothing on this order is ready to invoice. Deliver the goods first.",
            code="nothing_to_invoice",
        )
    return save_invoice(
        organization=organization,
        actor=actor,
        data={
            **data,
            "customer": so.customer,
            "sales_order": so,
            "customer_reference": data.get("customer_reference") or so.customer_reference,
            "lines": lines,
        },
    )


# ------------------------------------------------------------------ quotations (SAL-01)
def _quote_line_input(line: QuotationLine) -> dict[str, Any]:
    return {
        "product": line.product,
        "description": line.description,
        "quantity": line.quantity,
        "unit_price": line.unit_price,
        "tax_rate": line.tax_rate,
    }


@transaction.atomic
def save_quotation(
    *, organization: Organization, actor: User, data: dict[str, Any], quotation_id: Any = None
) -> Quotation:
    raw_lines = data.get("lines") or []
    if not raw_lines:
        raise ValidationFailed(field_errors={"lines": ["Add at least one line."]})
    customer: Customer = _same_org(organization, data["customer"], "customer")
    warehouse = _same_org(organization, data.get("warehouse"), "warehouse")
    if quotation_id:
        q = _get(Quotation, organization, quotation_id, "Quotation", lock=True)
        if q.status != QuoteStatus.DRAFT:
            raise InvalidStateTransition("Only draft quotations can be edited.")
        q.lines.all().delete()
    else:
        q = Quotation(organization=organization, created_by=actor, salesperson=actor)
    q.customer, q.warehouse = customer, warehouse
    q.quote_date = data.get("quote_date") or _today(organization)
    q.valid_until = data.get("valid_until")
    if q.valid_until and q.valid_until < q.quote_date:
        raise ValidationFailed(
            field_errors={"valid_until": ["Must be on or after the quote date."]}
        )
    q.customer_reference = data.get("customer_reference", "")
    q.notes = data.get("notes", "")
    q.updated_by = actor
    values = [_line_values(organization, raw) for raw in raw_lines]
    q.subtotal = sum((v["subtotal"] for v in values), ZERO)
    q.tax_total = sum((v["tax_amount"] for v in values), ZERO)
    q.grand_total = q.subtotal + q.tax_total
    q.save()
    QuotationLine.objects.bulk_create(
        [
            QuotationLine(
                organization=organization,
                quotation=q,
                line_no=i,
                created_by=actor,
                updated_by=actor,
                **v,
            )
            for i, v in enumerate(values, start=1)
        ]
    )
    _audit(organization, actor, "quotation_saved", q, total=str(q.grand_total))
    return q


@transaction.atomic
def send_quotation(*, organization: Organization, actor: User, quotation_id: Any) -> Quotation:
    """draft -> sent. Gets its number now, so drafts never burn numbers."""
    q = _get(Quotation, organization, quotation_id, "Quotation", lock=True)
    if q.status != QuoteStatus.DRAFT:
        raise InvalidStateTransition(f"Only draft quotations can be sent (this one is {q.status}).")
    if not q.customer.is_active:
        raise BusinessRuleViolation("The customer is archived.", code="customer_inactive")
    today = _today(organization)
    if q.valid_until and q.valid_until < today:
        raise ValidationFailed(field_errors={"valid_until": ["This date has already passed."]})
    q.number = next_document_number(
        organization=organization, doc_type="quotation", prefix="QT", on_date=q.quote_date
    )
    q.status = QuoteStatus.SENT
    q.sent_at = timezone.now()
    q.updated_by = actor
    q.save()
    _audit(organization, actor, "quotation_sent", q)
    return q


@transaction.atomic
def accept_quotation(*, organization: Organization, actor: User, quotation_id: Any) -> Quotation:
    """sent -> accepted, creating a draft sales order with the quotation's lines and prices."""
    q = _get(Quotation, organization, quotation_id, "Quotation", lock=True)
    if q.status == QuoteStatus.SENT and q.valid_until and q.valid_until < _today(organization):
        # The daily job marks it expired; refusing here covers the hours in between.
        raise BusinessRuleViolation(
            "This quotation expired on its valid-until date.", code="quotation_expired"
        )
    if q.status != QuoteStatus.SENT:
        raise InvalidStateTransition(
            f"Only sent quotations can be accepted (this one is {q.status})."
        )
    so = save_sales_order(
        organization=organization,
        actor=actor,
        data={
            "customer": q.customer,
            "warehouse": q.warehouse,
            "customer_reference": q.customer_reference or q.number,
            "notes": q.notes,
            "lines": [
                _quote_line_input(ln) for ln in q.lines.select_related("product", "tax_rate")
            ],
        },
    )
    q.status, q.sales_order = QuoteStatus.ACCEPTED, so
    q.decided_at, q.updated_by = timezone.now(), actor
    q.save()
    _audit(organization, actor, "quotation_accepted", q, sales_order=str(so.pk))
    return q


@transaction.atomic
def reject_quotation(*, organization: Organization, actor: User, quotation_id: Any) -> Quotation:
    q = _get(Quotation, organization, quotation_id, "Quotation", lock=True)
    if q.status != QuoteStatus.SENT:
        raise InvalidStateTransition(
            f"Only sent quotations can be rejected (this one is {q.status})."
        )
    q.status = QuoteStatus.REJECTED
    q.decided_at, q.updated_by = timezone.now(), actor
    q.save()
    _audit(organization, actor, "quotation_rejected", q)
    return q


@transaction.atomic
def delete_draft_quotation(*, organization: Organization, actor: User, quotation_id: Any) -> None:
    q = _get(Quotation, organization, quotation_id, "Quotation", lock=True)
    if q.status != QuoteStatus.DRAFT:
        raise InvalidStateTransition("Only draft quotations can be deleted.")
    _audit(organization, actor, "quotation_draft_deleted", q)
    q.delete()


def expire_quotations(*, organization: Organization, today: dt.date) -> int:
    """Daily: sent quotations past their valid-until date become expired."""
    return Quotation.objects.filter(
        organization=organization, status=QuoteStatus.SENT, valid_until__lt=today
    ).update(status=QuoteStatus.EXPIRED, updated_at=timezone.now())


# ------------------------------------------------------------------ overdue reminders
REMINDER_STAGES = (14, 7, 1)  # days past due; highest reached stage wins


def reminder_stage(days_overdue: int) -> int | None:
    for stage in REMINDER_STAGES:
        if days_overdue >= stage:
            return stage
    return None


@transaction.atomic
def emit_overdue_invoice_events(*, organization: Organization, today: dt.date) -> int:
    """Emit ``finance.invoice_overdue`` once per invoice per reminder stage
    (1, 7, 14 days). If several stages were missed (e.g. the job was down) only
    the highest is sent, so a customer never gets three reminders at once.
    Previously emitted stages are read back from the outbox."""
    from apps.automation.models import OutboxEvent

    from .selectors import overdue_invoices

    sent: dict[str, set[int]] = defaultdict(set)
    for p in OutboxEvent.objects.filter(
        organization=organization, event_type="finance.invoice_overdue"
    ).values_list("payload", flat=True):
        sent[str(p.get("invoice_id"))].add(int(p.get("reminder_stage", 0)))
    count = 0
    for inv in overdue_invoices(organization, today):
        stage = reminder_stage(inv["days_overdue"])
        if stage is None or any(s >= stage for s in sent[inv["id"]]):
            continue
        emit_event(
            organization=organization,
            event_type="finance.invoice_overdue",
            payload={
                "invoice_id": inv["id"],
                "number": inv["number"],
                "reminder_stage": stage,
                "days_overdue": inv["days_overdue"],
                "invoice_date": inv["invoice_date"],
                "due_date": inv["due_date"],
                "grand_total": inv["grand_total"],
                "amount_due": inv["amount_due"],
                "customer": inv["customer"],
            },
        )
        count += 1
    return count
