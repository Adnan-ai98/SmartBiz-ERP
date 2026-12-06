"""
Stock services. The only code allowed to create stock movements.

Two kinds of callers:

1. Inventory's own operations (adjustment, opening stock, transfer,
   revaluation) post their journal entry right here.
2. Business documents in later phases (delivery, goods receipt, returns) call
   ``receive_stock`` / ``issue_stock``, then post their own journal entry with
   the returned values and link it with ``link_movements_to_entry``, all in the
   same transaction. That keeps the accounting decision (e.g. Dr COGS vs Dr
   GRNI) with the document that knows it, while the stock maths stays here.

Concurrency: the (product, warehouse) StockLevel row is locked with
SELECT ... FOR UPDATE before reading the balance, so two people selling the
last unit at the same moment are serialised and only one succeeds.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Iterable
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from django.db import IntegrityError, transaction

from apps.audit.services import diff, record
from apps.automation.services import emit_event
from apps.core.exceptions import BusinessRuleViolation, NotFound, ValidationFailed
from apps.core.money import ZERO, quantize_money, quantize_unit, to_decimal
from apps.finance import services as ledger
from apps.finance.models import Account, JournalEntry

from .models import (
    INBOUND,
    OUTBOUND,
    MovementType,
    Product,
    ProductType,
    StockLevel,
    StockMovement,
    UnitOfMeasure,
    Warehouse,
)

if TYPE_CHECKING:
    from apps.accounts.models import User
    from apps.organizations.models import Organization

DEFAULT_UOMS = [
    ("pcs", "Pieces"),
    ("box", "Box"),
    ("kg", "Kilogram"),
    ("g", "Gram"),
    ("l", "Litre"),
    ("m", "Metre"),
    ("hr", "Hour"),
]


class InsufficientStock(BusinessRuleViolation):
    code = "insufficient_stock"
    default_message = "Not enough stock."


class DuplicateMovement(BusinessRuleViolation):
    code = "already_posted"
    default_message = "This document line has already moved stock."


# ------------------------------------------------------------------ seeding
@transaction.atomic
def seed_organization_inventory(organization: Organization) -> None:
    for code, name in DEFAULT_UOMS:
        UnitOfMeasure.objects.get_or_create(
            organization=organization, code=code, defaults={"name": name}
        )
    if not Warehouse.objects.filter(organization=organization).exists():
        Warehouse.objects.create(
            organization=organization, code="MAIN", name="Main Warehouse", is_default=True
        )


# ------------------------------------------------------------------ helpers
def _get(model: Any, organization: Organization, pk: Any, label: str) -> Any:
    obj = model.objects.filter(organization=organization, pk=pk).first()
    if obj is None:
        raise NotFound(f"{label} not found.")
    return obj


def _lock_level(organization: Organization, product: Product, warehouse: Warehouse) -> StockLevel:
    level = (
        StockLevel.objects.select_for_update().filter(product=product, warehouse=warehouse).first()
    )
    if level is None:
        try:
            with transaction.atomic():
                StockLevel.objects.create(
                    organization=organization, product=product, warehouse=warehouse
                )
        except IntegrityError:
            pass  # another transaction created it first
        level = StockLevel.objects.select_for_update().get(product=product, warehouse=warehouse)
    return level


def _apply(
    *,
    organization: Organization,
    actor: User | None,
    product: Product,
    warehouse: Warehouse,
    movement_type: str,
    quantity: Decimal,
    movement_date: dt.date,
    unit_cost: Decimal | None = None,
    total_cost: Decimal | None = None,
    source_type: str = "",
    source_id: Any = None,
    source_line_id: Any = None,
    transfer_group_id: Any = None,
    reason: str = "",
) -> StockMovement:
    """Write one movement and update the cached level. Caller holds the transaction."""
    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError("Stock services must run inside transaction.atomic()")
    if product.organization_id != organization.pk or warehouse.organization_id != organization.pk:
        raise NotFound()
    if product.product_type != ProductType.STOCK:
        raise BusinessRuleViolation(
            f"{product.sku} is not a stocked item.", code="not_stock_tracked"
        )
    if not warehouse.is_active:
        raise BusinessRuleViolation(
            f"Warehouse {warehouse.code} is archived.", code="warehouse_inactive"
        )

    mtype = MovementType(movement_type)
    qty = quantize_unit(quantity)
    level = _lock_level(organization, product, warehouse)
    old_qty, old_value, avg = level.quantity_on_hand, level.stock_value, level.average_cost

    if mtype in INBOUND:
        if qty <= 0:
            raise ValidationFailed(field_errors={"quantity": ["Must be greater than zero."]})
        if total_cost is None:
            cost = quantize_unit(unit_cost if unit_cost is not None else avg)
            if cost < 0:
                raise ValidationFailed(field_errors={"unit_cost": ["Cannot be negative."]})
            value = quantize_money(qty * cost)
        else:
            value = quantize_money(total_cost)
            cost = quantize_unit(value / qty)
    elif mtype in OUTBOUND:
        if qty >= 0:
            qty = -qty
        if qty == 0:
            raise ValidationFailed(field_errors={"quantity": ["Must not be zero."]})
        new_qty_check = old_qty + qty
        if new_qty_check < 0 and not organization.allow_negative_stock:
            raise InsufficientStock(
                f"Only {old_qty.normalize():f} of {product.sku} available in {warehouse.name}.",
                details={
                    "product_id": str(product.pk),
                    "warehouse_id": str(warehouse.pk),
                    "available": str(old_qty),
                    "requested": str(-qty),
                },
            )
        cost = avg
        if total_cost is not None:  # e.g. transfer_in mirrors transfer_out exactly
            value = quantize_money(total_cost)
        elif new_qty_check == 0:
            value = -old_value  # take the exact remaining value: no stray cents
        else:
            value = -quantize_money(-qty * avg)
    else:  # revaluation: value changes, quantity doesn't
        if qty != 0 or total_cost is None:
            raise ValidationFailed("A revaluation needs an amount and no quantity.")
        if old_qty <= 0:
            raise BusinessRuleViolation("Nothing on hand to revalue.", code="nothing_on_hand")
        value = quantize_money(total_cost)
        cost = ZERO

    new_qty = old_qty + qty
    new_value = old_value + value
    if new_qty > 0:
        new_avg = quantize_unit(new_value / new_qty)
        if new_avg < 0:
            raise BusinessRuleViolation(
                "This would make the stock value negative.", code="negative_value"
            )
    else:
        new_avg = avg if mtype not in INBOUND else cost

    try:
        with transaction.atomic():
            movement = StockMovement.objects.create(
                organization=organization,
                product=product,
                warehouse=warehouse,
                movement_type=mtype,
                quantity=qty,
                unit_cost=cost,
                total_cost=value,
                balance_after=new_qty,
                value_after=new_value,
                movement_date=movement_date,
                source_type=source_type,
                source_id=getattr(source_id, "pk", source_id),
                source_line_id=getattr(source_line_id, "pk", source_line_id),
                transfer_group_id=transfer_group_id,
                reason=reason[:255],
                created_by=actor,
                updated_by=actor,
            )
    except IntegrityError as exc:
        if "movement_one_per_source_line" in str(exc):
            raise DuplicateMovement(
                details={"source_type": source_type, "source_line_id": str(source_line_id)}
            ) from exc
        raise
    level.quantity_on_hand = new_qty
    level.stock_value = new_value
    level.average_cost = new_avg
    level.version += 1
    level.save(
        update_fields=["quantity_on_hand", "stock_value", "average_cost", "version", "updated_at"]
    )

    reorder = product.reorder_level
    if reorder > 0 and old_qty > reorder >= new_qty:
        emit_event(
            organization=organization,
            event_type="inventory.stock_low",
            payload={
                "product_id": product.pk,
                "sku": product.sku,
                "name": product.name,
                "warehouse_id": warehouse.pk,
                "warehouse": warehouse.name,
                "quantity_on_hand": new_qty,
                "reorder_level": reorder,
                "reorder_quantity": product.reorder_quantity,
            },
        )
    return movement


def link_movements_to_entry(movements: Iterable[StockMovement], entry: JournalEntry) -> None:
    """Record which journal entry valued these movements (the only allowed update)."""
    ids = [m.pk for m in movements]
    StockMovement.objects.filter(pk__in=ids, journal_entry__isnull=True).update(journal_entry=entry)
    for m in movements:
        m.journal_entry = entry


# ------------------------------------------------------------------ primitives for documents
def receive_stock(
    *,
    organization: Organization,
    actor: User | None,
    product: Product,
    warehouse: Warehouse,
    quantity: Decimal,
    unit_cost: Decimal,
    movement_date: dt.date,
    movement_type: str = MovementType.RECEIPT,
    **source: Any,
) -> StockMovement:
    if MovementType(movement_type) not in INBOUND:
        raise ValueError("receive_stock needs an inbound movement type")
    return _apply(
        organization=organization,
        actor=actor,
        product=product,
        warehouse=warehouse,
        movement_type=movement_type,
        quantity=quantity,
        unit_cost=unit_cost,
        movement_date=movement_date,
        **source,
    )


def issue_stock(
    *,
    organization: Organization,
    actor: User | None,
    product: Product,
    warehouse: Warehouse,
    quantity: Decimal,
    movement_date: dt.date,
    movement_type: str = MovementType.ISSUE,
    **source: Any,
) -> StockMovement:
    """Issue at current weighted average cost. Returns the movement (total_cost is negative)."""
    if MovementType(movement_type) not in OUTBOUND:
        raise ValueError("issue_stock needs an outbound movement type")
    return _apply(
        organization=organization,
        actor=actor,
        product=product,
        warehouse=warehouse,
        movement_type=movement_type,
        quantity=-abs(to_decimal(quantity)),
        movement_date=movement_date,
        **source,
    )


# ------------------------------------------------------------------ inventory's own operations
def _ledger_date(organization: Organization, d: dt.date | None) -> dt.date:
    return d or ledger._today(organization)


@transaction.atomic
def adjust_stock(
    *,
    organization: Organization,
    actor: User,
    product_id: Any,
    warehouse_id: Any,
    quantity_change: Decimal | str,
    reason: str,
    unit_cost: Decimal | str | None = None,
    movement_date: dt.date | None = None,
) -> StockMovement:
    """Count correction: gain (+) or loss (-), posted against Inventory Adjustment Expense."""
    change = quantize_unit(to_decimal(quantity_change))
    if change == 0:
        raise ValidationFailed(field_errors={"quantity_change": ["Must not be zero."]})
    if not reason.strip():
        raise ValidationFailed(field_errors={"reason": ["A reason is required for adjustments."]})
    product = _get(Product, organization, product_id, "Product")
    warehouse = _get(Warehouse, organization, warehouse_id, "Warehouse")
    day = _ledger_date(organization, movement_date)
    if change > 0:
        cost = to_decimal(unit_cost) if unit_cost not in (None, "") else None
        if cost is None:
            level = StockLevel.objects.filter(product=product, warehouse=warehouse).first()
            cost = level.average_cost if level and level.average_cost > 0 else product.standard_cost
        mv = _apply(
            organization=organization,
            actor=actor,
            product=product,
            warehouse=warehouse,
            movement_type=MovementType.ADJUSTMENT_IN,
            quantity=change,
            unit_cost=cost,
            movement_date=day,
            reason=reason,
        )
    else:
        mv = _apply(
            organization=organization,
            actor=actor,
            product=product,
            warehouse=warehouse,
            movement_type=MovementType.ADJUSTMENT_OUT,
            quantity=change,
            movement_date=day,
            reason=reason,
        )
    _post_value(
        organization,
        actor,
        [mv],
        offset_role="inventory_adjustment",
        day=day,
        memo=f"Stock adjustment {product.sku}: {reason}",
        source_type="stock_adjustment",
    )
    record(
        organization=organization,
        actor=actor,
        action="inventory.stock_adjusted",
        entity_type="product",
        entity_id=product.pk,
        entity_label=product.sku,
        changes={
            "warehouse": warehouse.code,
            "quantity": str(change),
            "value": str(mv.total_cost),
            "reason": reason,
        },
    )
    return mv


@transaction.atomic
def record_opening_stock(
    *,
    organization: Organization,
    actor: User,
    product_id: Any,
    warehouse_id: Any,
    quantity: Decimal | str,
    unit_cost: Decimal | str,
    movement_date: dt.date | None = None,
) -> StockMovement:
    """Initial stock when starting on SmartBiz: Dr Inventory / Cr Opening Balance Equity."""
    qty = quantize_unit(to_decimal(quantity))
    if qty <= 0:
        raise ValidationFailed(field_errors={"quantity": ["Must be greater than zero."]})
    product = _get(Product, organization, product_id, "Product")
    warehouse = _get(Warehouse, organization, warehouse_id, "Warehouse")
    day = _ledger_date(organization, movement_date)
    mv = _apply(
        organization=organization,
        actor=actor,
        product=product,
        warehouse=warehouse,
        movement_type=MovementType.OPENING,
        quantity=qty,
        unit_cost=to_decimal(unit_cost),
        movement_date=day,
        reason="Opening balance",
    )
    _post_value(
        organization,
        actor,
        [mv],
        offset_role="opening_balance_equity",
        day=day,
        memo=f"Opening stock {product.sku}",
        source_type="opening_stock",
    )
    record(
        organization=organization,
        actor=actor,
        action="inventory.opening_recorded",
        entity_type="product",
        entity_id=product.pk,
        entity_label=product.sku,
        changes={"warehouse": warehouse.code, "quantity": str(qty), "value": str(mv.total_cost)},
    )
    return mv


@transaction.atomic
def transfer_stock(
    *,
    organization: Organization,
    actor: User,
    product_id: Any,
    from_warehouse_id: Any,
    to_warehouse_id: Any,
    quantity: Decimal | str,
    movement_date: dt.date | None = None,
    reason: str = "",
) -> tuple[StockMovement, StockMovement]:
    """Paired out/in movements at the source's average cost. No ledger effect (one Inventory account)."""
    if str(from_warehouse_id) == str(to_warehouse_id):
        raise ValidationFailed(field_errors={"to_warehouse": ["Choose a different warehouse."]})
    qty = quantize_unit(to_decimal(quantity))
    if qty <= 0:
        raise ValidationFailed(field_errors={"quantity": ["Must be greater than zero."]})
    product = _get(Product, organization, product_id, "Product")
    src = _get(Warehouse, organization, from_warehouse_id, "Warehouse")
    dst = _get(Warehouse, organization, to_warehouse_id, "Warehouse")
    day = _ledger_date(organization, movement_date)
    group = uuid.uuid4()
    # Lock both levels in a fixed order (by id) so two opposite transfers can't deadlock.
    for wh in sorted([src, dst], key=lambda w: str(w.pk)):
        _lock_level(organization, product, wh)
    out = _apply(
        organization=organization,
        actor=actor,
        product=product,
        warehouse=src,
        movement_type=MovementType.TRANSFER_OUT,
        quantity=-qty,
        movement_date=day,
        transfer_group_id=group,
        reason=reason or f"Transfer to {dst.code}",
    )
    inn = _apply(
        organization=organization,
        actor=actor,
        product=product,
        warehouse=dst,
        movement_type=MovementType.TRANSFER_IN,
        quantity=qty,
        total_cost=-out.total_cost,
        movement_date=day,
        transfer_group_id=group,
        reason=reason or f"Transfer from {src.code}",
    )
    record(
        organization=organization,
        actor=actor,
        action="inventory.stock_transferred",
        entity_type="product",
        entity_id=product.pk,
        entity_label=product.sku,
        changes={
            "from": src.code,
            "to": dst.code,
            "quantity": str(qty),
            "value": str(inn.total_cost),
        },
    )
    return out, inn


def absorb_cost_variance(
    *,
    organization: Organization,
    actor: User | None,
    product: Product,
    warehouse: Warehouse,
    quantity: Decimal,
    variance: Decimal,
    movement_date: dt.date,
    memo: str,
    source_type: str,
    source_id: Any,
    source_line_id: Any,
) -> tuple[Decimal, StockMovement | None]:
    """Put the on-hand share of a purchase cost variance into the stock value (decision D11).

    ``variance`` belongs to ``quantity`` units bought earlier into ``warehouse``. The share
    still on hand is min(on hand, quantity) / quantity; that part revalues the stock
    (quantity 0 movement, the weighted average is recomputed). The caller posts the rest
    (stock already sold or consumed) to Purchase Price Variance and links the returned
    movement to its journal entry. A reduction never takes the stock value below zero:
    anything beyond that is left to the caller as well.

    Returns ``(amount put into inventory, movement or None)``. No journal entry is posted here.
    """
    if variance == 0 or quantity <= 0 or product.product_type != ProductType.STOCK:
        return ZERO, None
    level = _lock_level(organization, product, warehouse)
    on_hand = level.quantity_on_hand
    if on_hand <= 0 or not warehouse.is_active:
        return ZERO, None
    share = min(on_hand, quantity) / quantity
    to_inventory = quantize_money(variance * share)
    if to_inventory < 0 and level.stock_value + to_inventory < 0:
        to_inventory = -max(level.stock_value, ZERO)
    if to_inventory == 0:
        return ZERO, None
    mv = _apply(
        organization=organization,
        actor=actor,
        product=product,
        warehouse=warehouse,
        movement_type=MovementType.REVALUATION,
        quantity=ZERO,
        total_cost=to_inventory,
        movement_date=movement_date,
        source_type=source_type,
        source_id=source_id,
        source_line_id=source_line_id,
        reason=memo,
    )
    return mv.total_cost, mv


def revalue_stock(
    *,
    organization: Organization,
    actor: User | None,
    product: Product,
    warehouse: Warehouse,
    amount: Decimal,
    offset_account: Account,
    movement_date: dt.date,
    memo: str,
    journal_code: str = "STK",
    source_type: str = "",
    source_id: Any = None,
) -> StockMovement:
    """Change the value (not quantity) of stock on hand and post it against ``offset_account``.

    Generic building block for manual revaluations. Supplier-bill price variances
    (decision D11) use ``absorb_cost_variance`` instead, so the revaluation is part of
    the bill's own journal entry. Must run inside the caller's transaction.
    """
    mv = _apply(
        organization=organization,
        actor=actor,
        product=product,
        warehouse=warehouse,
        movement_type=MovementType.REVALUATION,
        quantity=ZERO,
        total_cost=amount,
        movement_date=movement_date,
        source_type=source_type,
        source_id=source_id,
        reason=memo,
    )
    inv = ledger.posting_account(organization, "inventory")
    entry = ledger.post_journal_entry(
        organization=organization,
        actor=actor,
        journal_code=journal_code,
        entry_date=movement_date,
        memo=memo,
        lines=[
            ledger.debit(inv, mv.total_cost, memo),
            ledger.credit(offset_account, mv.total_cost, memo),
        ],
        source_type=source_type or "stock_revaluation",
        source_id=source_id or mv.pk,
    )
    link_movements_to_entry([mv], entry)
    return mv


def _post_value(
    organization: Organization,
    actor: User | None,
    movements: list[StockMovement],
    *,
    offset_role: str,
    day: dt.date,
    memo: str,
    source_type: str,
) -> JournalEntry | None:
    """Post Inventory vs ``offset_role`` for the net value of the movements (skip if zero)."""
    value = sum((m.total_cost for m in movements), ZERO)
    if value == 0:
        return None
    inv = ledger.posting_account(organization, "inventory")
    offset = ledger.posting_account(organization, offset_role)
    entry = ledger.post_journal_entry(
        organization=organization,
        actor=actor,
        journal_code="STK",
        entry_date=day,
        memo=memo,
        lines=[
            ledger.debit(inv, value, memo),
            ledger.credit(offset, value, memo),
        ],  # negatives flip sides
        source_type=source_type,
        source_id=movements[0].pk,
    )
    link_movements_to_entry(movements, entry)
    return entry


# ------------------------------------------------------------------ master data
PRODUCT_FIELDS = (
    "sku",
    "name",
    "description",
    "category",
    "uom",
    "product_type",
    "sale_price",
    "standard_cost",
    "reorder_level",
    "reorder_quantity",
    "default_tax_rate",
    "barcode",
    "is_active",
)


@transaction.atomic
def save_product(
    *, organization: Organization, actor: User, data: dict[str, Any], product: Product | None = None
) -> Product:
    is_new = product is None
    if (
        product is not None
        and "product_type" in data
        and data["product_type"] != product.product_type
    ) and StockMovement.objects.filter(product=product).exists():
        raise BusinessRuleViolation(
            "The type of a product with stock history cannot change.", code="product_in_use"
        )
    obj = product or Product(organization=organization, created_by=actor)
    before = {} if is_new else {f: getattr(obj, f) for f in data}
    for k, v in data.items():
        setattr(obj, k, v)
    obj.updated_by = actor
    try:
        with transaction.atomic():
            obj.save()
    except IntegrityError as exc:
        raise ValidationFailed(
            field_errors={"sku": ["A product with this SKU already exists."]}
        ) from exc
    after = {f: getattr(obj, f) for f in data}
    record(
        organization=organization,
        actor=actor,
        action="inventory.product_created" if is_new else "inventory.product_updated",
        entity_type="product",
        entity_id=obj.pk,
        entity_label=obj.sku,
        changes={}
        if is_new
        else diff({k: str(v) for k, v in before.items()}, {k: str(v) for k, v in after.items()}),
    )
    return obj


@transaction.atomic
def save_warehouse(
    *,
    organization: Organization,
    actor: User,
    data: dict[str, Any],
    warehouse: Warehouse | None = None,
) -> Warehouse:
    obj = warehouse or Warehouse(organization=organization, created_by=actor)
    if warehouse is not None and data.get("is_active") is False:
        if StockLevel.objects.filter(warehouse=warehouse).exclude(quantity_on_hand=0).exists():
            raise BusinessRuleViolation(
                "Move or adjust the stock in this warehouse before archiving it.",
                code="warehouse_not_empty",
            )
        if warehouse.is_default:
            raise BusinessRuleViolation(
                "Choose another default warehouse first.", code="default_warehouse"
            )
    if data.get("is_default"):
        Warehouse.objects.filter(organization=organization, is_default=True).exclude(
            pk=obj.pk
        ).update(is_default=False)
    for k, v in data.items():
        setattr(obj, k, v)
    obj.updated_by = actor
    try:
        with transaction.atomic():
            obj.save()
    except IntegrityError as exc:
        raise ValidationFailed(
            field_errors={"code": ["A warehouse with this code already exists."]}
        ) from exc
    record(
        organization=organization,
        actor=actor,
        action="inventory.warehouse_saved",
        entity_type="warehouse",
        entity_id=obj.pk,
        entity_label=obj.code,
    )
    return obj
