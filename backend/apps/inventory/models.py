"""
Inventory as a ledger.

``StockMovement`` is append-only, like a bank statement: every change in stock
is a new row, and nothing is ever overwritten. ``StockLevel`` is a cached
running balance per (product, warehouse) that services update in the *same*
transaction as the movement, so it always equals the sum of movements.

Valuation is weighted average cost (decision D6). ``StockLevel.stock_value``
keeps the exact running SUM(total_cost) at 2 decimals; ``average_cost`` (4 dp)
is stock_value / quantity. Keeping the exact value (instead of re-deriving it
from quantity x average) means issuing the last unit takes the stock value to
exactly 0.00, so no stray cents ever separate the stock report from the
Inventory ledger account.
"""

from __future__ import annotations

from django.db import models

from apps.core.money import MONEY_DECIMALS, MONEY_MAX_DIGITS, UNIT_DECIMALS, UNIT_MAX_DIGITS
from apps.organizations.tenancy import TenantModel


def _unit(**kw: object) -> models.DecimalField:
    return models.DecimalField(max_digits=UNIT_MAX_DIGITS, decimal_places=UNIT_DECIMALS, **kw)  # type: ignore[arg-type]


def _money(**kw: object) -> models.DecimalField:
    return models.DecimalField(max_digits=MONEY_MAX_DIGITS, decimal_places=MONEY_DECIMALS, **kw)  # type: ignore[arg-type]


class ProductCategory(TenantModel):
    name = models.CharField(max_length=255)
    parent = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="children"
    )

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "product categories"
        constraints = [
            models.UniqueConstraint(fields=["organization", "name"], name="category_org_name_uniq")
        ]

    def __str__(self) -> str:
        return self.name


class UnitOfMeasure(TenantModel):
    code = models.CharField(max_length=20)
    name = models.CharField(max_length=100)

    class Meta:
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "code"], name="uom_org_code_uniq")
        ]

    def __str__(self) -> str:
        return self.code


class ProductType(models.TextChoices):
    STOCK = "stock", "Stocked item"
    SERVICE = "service", "Service"
    CONSUMABLE = "consumable", "Consumable (not tracked)"


class Product(TenantModel):
    sku = models.CharField(max_length=64)
    name = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    category = models.ForeignKey(
        ProductCategory, null=True, blank=True, on_delete=models.PROTECT, related_name="products"
    )
    uom = models.ForeignKey(UnitOfMeasure, on_delete=models.PROTECT, related_name="products")
    product_type = models.CharField(
        max_length=20, choices=ProductType.choices, default=ProductType.STOCK
    )
    sale_price = _unit(default=0)
    standard_cost = _unit(default=0)
    reorder_level = _unit(default=0)
    reorder_quantity = _unit(default=0)
    default_tax_rate = models.ForeignKey(
        "finance.TaxRate", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    barcode = models.CharField(max_length=64, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "sku"], name="product_org_sku_uniq"),
            models.UniqueConstraint(fields=["organization", "id"], name="product_org_id_uniq"),
            models.CheckConstraint(
                condition=models.Q(product_type__in=ProductType.values), name="product_type_valid"
            ),
            models.CheckConstraint(
                condition=models.Q(
                    sale_price__gte=0,
                    standard_cost__gte=0,
                    reorder_level__gte=0,
                    reorder_quantity__gte=0,
                ),
                name="product_amounts_non_negative",
            ),
        ]
        indexes = [
            models.Index(
                fields=["organization", "is_active", "name"], name="product_org_active_idx"
            )
        ]

    def __str__(self) -> str:
        return f"{self.sku} {self.name}"

    @property
    def is_stock_tracked(self) -> bool:
        return self.product_type == ProductType.STOCK


class Warehouse(TenantModel):
    code = models.CharField(max_length=20)
    name = models.CharField(max_length=255)
    address = models.TextField(blank=True)
    is_default = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["-is_default", "code"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "code"], name="warehouse_org_code_uniq"
            ),
            models.UniqueConstraint(fields=["organization", "id"], name="warehouse_org_id_uniq"),
            models.UniqueConstraint(
                fields=["organization"],
                condition=models.Q(is_default=True),
                name="warehouse_one_default",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.code} {self.name}"


class StockLevel(TenantModel):
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="stock_levels")
    warehouse = models.ForeignKey(Warehouse, on_delete=models.PROTECT, related_name="stock_levels")
    quantity_on_hand = _unit(default=0)
    quantity_reserved = _unit(default=0)
    average_cost = _unit(default=0)
    stock_value = _money(default=0)
    version = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["product__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["product", "warehouse"], name="stocklevel_product_wh_uniq"
            ),
            models.CheckConstraint(
                condition=models.Q(quantity_reserved__gte=0), name="stocklevel_reserved_ge_0"
            ),
        ]
        indexes = [models.Index(fields=["organization", "warehouse"], name="stocklevel_org_wh_idx")]


class MovementType(models.TextChoices):
    RECEIPT = "receipt", "Receipt"
    ISSUE = "issue", "Issue"
    TRANSFER_OUT = "transfer_out", "Transfer out"
    TRANSFER_IN = "transfer_in", "Transfer in"
    ADJUSTMENT_IN = "adjustment_in", "Adjustment in"
    ADJUSTMENT_OUT = "adjustment_out", "Adjustment out"
    RETURN_IN = "return_in", "Return in"
    RETURN_OUT = "return_out", "Return out"
    OPENING = "opening", "Opening balance"
    REVALUATION = "revaluation", "Revaluation"


INBOUND = {
    MovementType.RECEIPT,
    MovementType.TRANSFER_IN,
    MovementType.ADJUSTMENT_IN,
    MovementType.RETURN_IN,
    MovementType.OPENING,
}
OUTBOUND = {
    MovementType.ISSUE,
    MovementType.TRANSFER_OUT,
    MovementType.ADJUSTMENT_OUT,
    MovementType.RETURN_OUT,
}


class StockMovement(TenantModel):
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="movements")
    warehouse = models.ForeignKey(Warehouse, on_delete=models.PROTECT, related_name="movements")
    movement_type = models.CharField(max_length=20, choices=MovementType.choices)
    quantity = _unit()  # signed: + in, - out, 0 for revaluation
    unit_cost = _unit(default=0)
    total_cost = _money(default=0)  # signed value change
    balance_after = _unit()
    value_after = _money()
    movement_date = models.DateField()
    source_type = models.CharField(max_length=50, blank=True)
    source_id = models.UUIDField(null=True, blank=True)
    source_line_id = models.UUIDField(null=True, blank=True)
    journal_entry = models.ForeignKey(
        "finance.JournalEntry",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="stock_movements",
    )
    transfer_group_id = models.UUIDField(null=True, blank=True)
    reason = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-movement_date", "-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(movement_type__in=MovementType.values),
                name="movement_type_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(movement_type__in=sorted(t.value for t in INBOUND), quantity__gt=0)
                    | models.Q(movement_type__in=sorted(t.value for t in OUTBOUND), quantity__lt=0)
                    | models.Q(movement_type=MovementType.REVALUATION, quantity=0)
                ),
                name="movement_sign_matches_type",
            ),
            # The same delivery/receipt line can never be issued/received twice.
            models.UniqueConstraint(
                fields=["organization", "source_type", "source_line_id", "movement_type"],
                condition=models.Q(source_line_id__isnull=False),
                name="movement_one_per_source_line",
            ),
        ]
        indexes = [
            models.Index(
                fields=["organization", "product", "movement_date"], name="movement_ledger_idx"
            ),
            models.Index(fields=["source_type", "source_id"], name="movement_source_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.movement_type} {self.quantity} of {self.product_id}"
