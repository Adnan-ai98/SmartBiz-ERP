from __future__ import annotations

from rest_framework import serializers

from apps.finance.models import TaxRate
from apps.organizations.tenancy import TenantPrimaryKeyRelatedField

from .models import Product, ProductCategory, StockLevel, StockMovement, UnitOfMeasure, Warehouse


class CategorySerializer(serializers.ModelSerializer):
    parent = TenantPrimaryKeyRelatedField(  # type: ignore[assignment]
        queryset=ProductCategory.objects.all(), allow_null=True, required=False
    )

    class Meta:
        model = ProductCategory
        fields = ["id", "name", "parent"]


class UnitSerializer(serializers.ModelSerializer):
    class Meta:
        model = UnitOfMeasure
        fields = ["id", "code", "name"]


class ProductSerializer(serializers.ModelSerializer):
    category = TenantPrimaryKeyRelatedField(
        queryset=ProductCategory.objects.all(), allow_null=True, required=False
    )
    uom = TenantPrimaryKeyRelatedField(queryset=UnitOfMeasure.objects.all())
    default_tax_rate = TenantPrimaryKeyRelatedField(
        queryset=TaxRate.objects.all(), allow_null=True, required=False
    )
    category_name = serializers.CharField(source="category.name", read_only=True, default=None)
    uom_code = serializers.CharField(source="uom.code", read_only=True)
    on_hand = serializers.DecimalField(
        max_digits=18, decimal_places=4, read_only=True, default=None
    )
    value = serializers.DecimalField(max_digits=18, decimal_places=2, read_only=True, default=None)

    class Meta:
        model = Product
        fields = [
            "id",
            "sku",
            "name",
            "description",
            "category",
            "category_name",
            "uom",
            "uom_code",
            "product_type",
            "sale_price",
            "standard_cost",
            "reorder_level",
            "reorder_quantity",
            "default_tax_rate",
            "barcode",
            "is_active",
            "on_hand",
            "value",
            "created_at",
        ]
        read_only_fields = ["is_active"]

    def validate(self, attrs):  # type: ignore[no-untyped-def]
        for f in ("sale_price", "standard_cost", "reorder_level", "reorder_quantity"):
            if f in attrs and attrs[f] < 0:
                raise serializers.ValidationError({f: "Cannot be negative."})
        return attrs


class WarehouseSerializer(serializers.ModelSerializer):
    class Meta:
        model = Warehouse
        fields = ["id", "code", "name", "address", "is_default", "is_active"]


class StockLevelSerializer(serializers.ModelSerializer):
    product = serializers.SerializerMethodField()
    warehouse = serializers.SerializerMethodField()
    below_reorder = serializers.SerializerMethodField()

    class Meta:
        model = StockLevel
        fields = [
            "id",
            "product",
            "warehouse",
            "quantity_on_hand",
            "quantity_reserved",
            "average_cost",
            "stock_value",
            "below_reorder",
        ]

    def get_product(self, obj: StockLevel) -> dict[str, str]:
        p = obj.product
        return {
            "id": str(p.pk),
            "sku": p.sku,
            "name": p.name,
            "uom": p.uom.code,
            "reorder_level": str(p.reorder_level),
        }

    def get_warehouse(self, obj: StockLevel) -> dict[str, str]:
        return {"id": str(obj.warehouse.pk), "code": obj.warehouse.code, "name": obj.warehouse.name}

    def get_below_reorder(self, obj: StockLevel) -> bool:
        r = obj.product.reorder_level
        return bool(r > 0 and obj.quantity_on_hand <= r)


class MovementSerializer(serializers.ModelSerializer):
    product = serializers.SerializerMethodField()
    warehouse = serializers.CharField(source="warehouse.code")
    journal_entry = serializers.SerializerMethodField()
    created_by = serializers.EmailField(source="created_by.email", default=None)

    class Meta:
        model = StockMovement
        fields = [
            "id",
            "movement_date",
            "movement_type",
            "product",
            "warehouse",
            "quantity",
            "unit_cost",
            "total_cost",
            "balance_after",
            "value_after",
            "source_type",
            "source_id",
            "reason",
            "journal_entry",
            "transfer_group_id",
            "created_by",
            "created_at",
        ]

    def get_product(self, obj: StockMovement) -> dict[str, str]:
        return {"id": str(obj.product_id), "sku": obj.product.sku, "name": obj.product.name}

    def get_journal_entry(self, obj: StockMovement) -> dict[str, str] | None:
        e = obj.journal_entry
        return {"id": str(e.pk), "number": e.number} if e else None


class AdjustmentInput(serializers.Serializer):
    product = serializers.UUIDField()
    warehouse = serializers.UUIDField()
    quantity_change = serializers.DecimalField(max_digits=18, decimal_places=4)
    unit_cost = serializers.DecimalField(
        max_digits=18, decimal_places=4, required=False, allow_null=True, min_value=0
    )
    reason = serializers.CharField(max_length=255)
    movement_date = serializers.DateField(required=False)


class OpeningInput(serializers.Serializer):
    product = serializers.UUIDField()
    warehouse = serializers.UUIDField()
    quantity = serializers.DecimalField(max_digits=18, decimal_places=4)
    unit_cost = serializers.DecimalField(max_digits=18, decimal_places=4, min_value=0)
    movement_date = serializers.DateField(required=False)


class TransferInput(serializers.Serializer):
    product = serializers.UUIDField()
    from_warehouse = serializers.UUIDField()
    to_warehouse = serializers.UUIDField()
    quantity = serializers.DecimalField(max_digits=18, decimal_places=4)
    movement_date = serializers.DateField(required=False)
    reason = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")
