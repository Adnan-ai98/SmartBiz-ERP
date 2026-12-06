from __future__ import annotations

from decimal import Decimal
from typing import Any

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.finance.models import Account, PaymentMethod, TaxRate
from apps.inventory.models import Product, Warehouse
from apps.organizations.tenancy import TenantPrimaryKeyRelatedField

from .models import (
    GoodsReceipt,
    GoodsReceiptLine,
    PurchaseOrder,
    PurchaseOrderLine,
    PurchaseRequest,
    PurchaseRequestLine,
    Supplier,
    SupplierBill,
    SupplierBillLine,
    SupplierPayment,
    SupplierPaymentAllocation,
)

MONEY = {"max_digits": 18, "decimal_places": 2}


def _ref(obj: Any, label: str = "name") -> dict[str, Any] | None:
    if obj is None:
        return None
    return {"id": str(obj.pk), label: getattr(obj, label)}


# ------------------------------------------------------------------ suppliers
class SupplierSerializer(serializers.ModelSerializer):
    code = serializers.CharField(max_length=30, required=False, allow_blank=True)

    class Meta:
        model = Supplier
        fields = [
            "id",
            "code",
            "name",
            "email",
            "phone",
            "tax_id",
            "address",
            "contact_name",
            "payment_terms_days",
            "notes",
            "is_active",
            "created_at",
        ]
        read_only_fields = ["is_active"]


# ------------------------------------------------------------------ purchase orders
class POLineInput(serializers.Serializer):
    product = TenantPrimaryKeyRelatedField(
        queryset=Product.objects.all(), required=False, allow_null=True
    )
    expense_account = TenantPrimaryKeyRelatedField(
        queryset=Account.objects.all(), required=False, allow_null=True
    )
    tax_rate = TenantPrimaryKeyRelatedField(
        queryset=TaxRate.objects.all(), required=False, allow_null=True
    )
    description = serializers.CharField(max_length=255, required=False, allow_blank=True)
    quantity = serializers.DecimalField(max_digits=18, decimal_places=4)
    unit_cost = serializers.DecimalField(max_digits=18, decimal_places=4)


class POInput(serializers.Serializer):
    supplier = TenantPrimaryKeyRelatedField(queryset=Supplier.objects.all())
    warehouse = TenantPrimaryKeyRelatedField(
        queryset=Warehouse.objects.all(), required=False, allow_null=True
    )
    order_date = serializers.DateField(required=False, allow_null=True)
    expected_date = serializers.DateField(required=False, allow_null=True)
    supplier_reference = serializers.CharField(max_length=100, required=False, allow_blank=True)
    notes = serializers.CharField(required=False, allow_blank=True)
    lines = POLineInput(many=True)


class POLineSerializer(serializers.ModelSerializer):
    product = serializers.SerializerMethodField()
    expense_account = serializers.SerializerMethodField()
    tax_rate = serializers.SerializerMethodField()

    class Meta:
        model = PurchaseOrderLine
        fields = [
            "id",
            "line_no",
            "product",
            "description",
            "expense_account",
            "quantity",
            "unit_cost",
            "tax_rate",
            "tax_percent",
            "subtotal",
            "tax_amount",
            "total",
            "quantity_received",
            "quantity_billed",
        ]

    def get_product(self, obj: PurchaseOrderLine) -> dict[str, Any] | None:
        p = obj.product
        return {"id": str(p.pk), "sku": p.sku, "name": p.name} if p else None

    def get_expense_account(self, obj: PurchaseOrderLine) -> dict[str, Any] | None:
        a = obj.expense_account
        return {"id": str(a.pk), "code": a.code, "name": a.name} if a else None

    def get_tax_rate(self, obj: PurchaseOrderLine) -> dict[str, Any] | None:
        return _ref(obj.tax_rate)


class POListSerializer(serializers.ModelSerializer):
    supplier = serializers.SerializerMethodField()

    class Meta:
        model = PurchaseOrder
        fields = [
            "id",
            "number",
            "supplier",
            "status",
            "order_date",
            "expected_date",
            "supplier_reference",
            "subtotal",
            "tax_total",
            "grand_total",
            "created_at",
        ]

    def get_supplier(self, obj: PurchaseOrder) -> dict[str, Any] | None:
        return _ref(obj.supplier)


class _DocRefSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    number = serializers.CharField()
    status = serializers.CharField()


class PODetailSerializer(POListSerializer):
    warehouse = serializers.SerializerMethodField()
    lines = POLineSerializer(many=True, read_only=True)
    receipts = serializers.SerializerMethodField()
    bills = serializers.SerializerMethodField()

    class Meta(POListSerializer.Meta):
        fields = [*POListSerializer.Meta.fields, "warehouse", "notes", "lines", "receipts", "bills"]

    def get_warehouse(self, obj: PurchaseOrder) -> dict[str, Any] | None:
        return _ref(obj.warehouse)

    def get_receipts(self, obj: PurchaseOrder) -> list[dict[str, Any]]:
        return GoodsReceiptSerializer(
            obj.receipts.prefetch_related("lines__product"), many=True
        ).data  # type: ignore[return-value]

    def get_bills(self, obj: PurchaseOrder) -> list[dict[str, Any]]:
        return [
            {
                "id": str(b.pk),
                "number": b.number,
                "status": b.status,
                "grand_total": str(b.grand_total),
                "payment_status": b.payment_status,
            }
            for b in obj.bills.all()
        ]


# ------------------------------------------------------------------ goods receipts
class ReceiveLineInput(serializers.Serializer):
    order_line = TenantPrimaryKeyRelatedField(queryset=PurchaseOrderLine.objects.all())
    quantity = serializers.DecimalField(max_digits=18, decimal_places=4, min_value=0)


class ReceiveInput(serializers.Serializer):
    receipt_date = serializers.DateField(required=False, allow_null=True)
    warehouse = TenantPrimaryKeyRelatedField(
        queryset=Warehouse.objects.all(), required=False, allow_null=True
    )
    supplier_delivery_note = serializers.CharField(max_length=100, required=False, allow_blank=True)
    notes = serializers.CharField(required=False, allow_blank=True)
    lines = ReceiveLineInput(many=True)


class GoodsReceiptLineSerializer(serializers.ModelSerializer):
    product = serializers.SerializerMethodField()

    class Meta:
        model = GoodsReceiptLine
        fields = [
            "id",
            "order_line",
            "product",
            "quantity",
            "unit_cost",
            "value",
            "quantity_billed",
            "value_billed",
        ]

    def get_product(self, obj: GoodsReceiptLine) -> dict[str, Any]:
        return {"id": str(obj.product.pk), "sku": obj.product.sku, "name": obj.product.name}


class GoodsReceiptSerializer(serializers.ModelSerializer):
    lines = GoodsReceiptLineSerializer(many=True, read_only=True)
    purchase_order = serializers.SerializerMethodField()
    warehouse = serializers.SerializerMethodField()
    journal_entry = serializers.SerializerMethodField()

    class Meta:
        model = GoodsReceipt
        fields = [
            "id",
            "number",
            "status",
            "purchase_order",
            "warehouse",
            "receipt_date",
            "supplier_delivery_note",
            "notes",
            "journal_entry",
            "posted_at",
            "lines",
        ]

    def get_purchase_order(self, obj: GoodsReceipt) -> dict[str, Any]:
        po = obj.purchase_order
        return {"id": str(po.pk), "number": po.number, "supplier": _ref(po.supplier)}

    def get_warehouse(self, obj: GoodsReceipt) -> dict[str, Any] | None:
        return _ref(obj.warehouse)

    def get_journal_entry(self, obj: GoodsReceipt) -> dict[str, Any] | None:
        return _ref(obj.journal_entry, "number")


# ------------------------------------------------------------------ bills
class BillLineInput(serializers.Serializer):
    receipt_line = TenantPrimaryKeyRelatedField(
        queryset=GoodsReceiptLine.objects.all(), required=False, allow_null=True
    )
    order_line = TenantPrimaryKeyRelatedField(
        queryset=PurchaseOrderLine.objects.all(), required=False, allow_null=True
    )
    expense_account = TenantPrimaryKeyRelatedField(
        queryset=Account.objects.all(), required=False, allow_null=True
    )
    tax_rate = TenantPrimaryKeyRelatedField(
        queryset=TaxRate.objects.all(), required=False, allow_null=True
    )
    description = serializers.CharField(max_length=255, required=False, allow_blank=True)
    quantity = serializers.DecimalField(max_digits=18, decimal_places=4)
    unit_cost = serializers.DecimalField(max_digits=18, decimal_places=4, required=False)


class BillInput(serializers.Serializer):
    supplier = TenantPrimaryKeyRelatedField(queryset=Supplier.objects.all())
    purchase_order = TenantPrimaryKeyRelatedField(
        queryset=PurchaseOrder.objects.all(), required=False, allow_null=True
    )
    supplier_reference = serializers.CharField(max_length=100, required=False, allow_blank=True)
    bill_date = serializers.DateField(required=False, allow_null=True)
    due_date = serializers.DateField(required=False, allow_null=True)
    notes = serializers.CharField(required=False, allow_blank=True)
    lines = BillLineInput(many=True)


class BillFromOrderInput(serializers.Serializer):
    supplier_reference = serializers.CharField(max_length=100, required=False, allow_blank=True)
    bill_date = serializers.DateField(required=False, allow_null=True)


class BillLineSerializer(serializers.ModelSerializer):
    product = serializers.SerializerMethodField()
    expense_account = serializers.SerializerMethodField()
    tax_rate = serializers.SerializerMethodField()
    receipt = serializers.SerializerMethodField()
    receipt_unit_cost = serializers.SerializerMethodField()
    over_tolerance = serializers.SerializerMethodField()

    class Meta:
        model = SupplierBillLine
        fields = [
            "id",
            "line_no",
            "receipt_line",
            "receipt",
            "receipt_unit_cost",
            "order_line",
            "product",
            "expense_account",
            "description",
            "quantity",
            "unit_cost",
            "tax_rate",
            "tax_percent",
            "subtotal",
            "tax_amount",
            "total",
            "variance_amount",
            "variance_percent",
            "variance_to_inventory",
            "variance_to_ppv",
            "over_tolerance",
        ]

    def get_product(self, obj: SupplierBillLine) -> dict[str, Any] | None:
        p = obj.product
        return {"id": str(p.pk), "sku": p.sku, "name": p.name} if p else None

    def get_expense_account(self, obj: SupplierBillLine) -> dict[str, Any] | None:
        a = obj.expense_account
        return {"id": str(a.pk), "code": a.code, "name": a.name} if a else None

    def get_tax_rate(self, obj: SupplierBillLine) -> dict[str, Any] | None:
        return _ref(obj.tax_rate)

    def get_receipt(self, obj: SupplierBillLine) -> dict[str, Any] | None:
        rl = obj.receipt_line
        return {"id": str(rl.receipt_id), "number": rl.receipt.number} if rl else None

    def get_receipt_unit_cost(self, obj: SupplierBillLine) -> str | None:
        rl = obj.receipt_line
        return str(rl.unit_cost) if rl else None

    def get_over_tolerance(self, obj: SupplierBillLine) -> bool:
        from .services import _over_tolerance

        tolerance = self.context.get("variance_tolerance")
        if tolerance is None:
            tolerance = obj.organization.price_variance_tolerance_percent
        return _over_tolerance(obj, tolerance)


class BillListSerializer(serializers.ModelSerializer):
    supplier = serializers.SerializerMethodField()
    amount_due = serializers.DecimalField(**MONEY, read_only=True)  # type: ignore[arg-type]
    purchase_order = serializers.SerializerMethodField()

    class Meta:
        model = SupplierBill
        fields = [
            "id",
            "number",
            "supplier",
            "purchase_order",
            "supplier_reference",
            "status",
            "bill_date",
            "due_date",
            "subtotal",
            "tax_total",
            "grand_total",
            "amount_paid",
            "amount_due",
            "payment_status",
            "variance_status",
            "price_variance_total",
            "created_at",
        ]

    def get_supplier(self, obj: SupplierBill) -> dict[str, Any] | None:
        return _ref(obj.supplier)

    def get_purchase_order(self, obj: SupplierBill) -> dict[str, Any] | None:
        return _ref(obj.purchase_order, "number")


class BillDetailSerializer(BillListSerializer):
    lines = serializers.SerializerMethodField()
    journal_entry = serializers.SerializerMethodField()
    payments = serializers.SerializerMethodField()
    variance_decided_by = serializers.SerializerMethodField()
    # Separation of duties (D11): these two users can't decide the bill's price variance.
    created_by = serializers.SerializerMethodField()
    updated_by = serializers.SerializerMethodField()
    variance_tolerance_percent = serializers.DecimalField(
        source="organization.price_variance_tolerance_percent",
        max_digits=7,
        decimal_places=4,
        read_only=True,
    )

    class Meta(BillListSerializer.Meta):
        fields = [
            *BillListSerializer.Meta.fields,
            "notes",
            "journal_entry",
            "posted_at",
            "lines",
            "payments",
            "variance_tolerance_percent",
            "variance_decided_by",
            "variance_decided_at",
            "variance_comment",
            "created_by",
            "updated_by",
        ]

    @extend_schema_field(BillLineSerializer(many=True))
    def get_lines(self, obj: SupplierBill) -> Any:
        tolerance = obj.organization.price_variance_tolerance_percent
        return BillLineSerializer(
            obj.lines.all(), many=True, context={"variance_tolerance": tolerance}
        ).data

    def get_variance_decided_by(self, obj: SupplierBill) -> dict[str, Any] | None:
        u = obj.variance_decided_by
        return {"id": str(u.pk), "name": u.full_name} if u else None

    def get_created_by(self, obj: SupplierBill) -> dict[str, Any] | None:
        u = obj.created_by
        return {"id": str(u.pk), "name": u.full_name} if u else None

    def get_updated_by(self, obj: SupplierBill) -> dict[str, Any] | None:
        u = obj.updated_by
        return {"id": str(u.pk), "name": u.full_name} if u else None

    def get_journal_entry(self, obj: SupplierBill) -> dict[str, Any] | None:
        return _ref(obj.journal_entry, "number")

    def get_payments(self, obj: SupplierBill) -> list[dict[str, Any]]:
        return [
            {
                "id": str(a.payment_id),
                "number": a.payment.number,
                "payment_date": a.payment.payment_date,
                "amount": str(a.amount),
            }
            for a in obj.allocations.select_related("payment")
        ]


# ------------------------------------------------------------------ payments
class BillAllocationInput(serializers.Serializer):
    bill = TenantPrimaryKeyRelatedField(queryset=SupplierBill.objects.all())
    amount = serializers.DecimalField(max_digits=18, decimal_places=2, min_value=0)


class SupplierPaymentInput(serializers.Serializer):
    supplier = TenantPrimaryKeyRelatedField(queryset=Supplier.objects.all())
    payment_method = TenantPrimaryKeyRelatedField(queryset=PaymentMethod.objects.all())
    amount = serializers.DecimalField(max_digits=18, decimal_places=2)
    payment_date = serializers.DateField(required=False, allow_null=True)
    reference = serializers.CharField(max_length=100, required=False, allow_blank=True)
    notes = serializers.CharField(required=False, allow_blank=True)
    allocations = BillAllocationInput(many=True)


class BillAllocationSerializer(serializers.ModelSerializer):
    bill = serializers.SerializerMethodField()

    class Meta:
        model = SupplierPaymentAllocation
        fields = ["id", "bill", "amount"]

    def get_bill(self, obj: SupplierPaymentAllocation) -> dict[str, Any] | None:
        return _ref(obj.bill, "number")


class SupplierPaymentSerializer(serializers.ModelSerializer):
    supplier = serializers.SerializerMethodField()
    payment_method = serializers.SerializerMethodField()
    journal_entry = serializers.SerializerMethodField()
    allocations = BillAllocationSerializer(many=True, read_only=True)

    class Meta:
        model = SupplierPayment
        fields = [
            "id",
            "number",
            "supplier",
            "payment_date",
            "payment_method",
            "amount",
            "reference",
            "notes",
            "journal_entry",
            "allocations",
            "created_at",
        ]

    def get_supplier(self, obj: SupplierPayment) -> dict[str, Any] | None:
        return _ref(obj.supplier)

    def get_payment_method(self, obj: SupplierPayment) -> dict[str, Any] | None:
        return _ref(obj.payment_method)

    def get_journal_entry(self, obj: SupplierPayment) -> dict[str, Any] | None:
        return _ref(obj.journal_entry, "number")


# ------------------------------------------------------------------ purchase requests
class PRLineInput(serializers.Serializer):
    product = TenantPrimaryKeyRelatedField(
        queryset=Product.objects.all(), required=False, allow_null=True
    )
    description = serializers.CharField(max_length=255, required=False, allow_blank=True)
    quantity = serializers.DecimalField(max_digits=18, decimal_places=4)
    estimated_unit_cost = serializers.DecimalField(
        max_digits=18, decimal_places=4, required=False, allow_null=True
    )


class PRInput(serializers.Serializer):
    needed_by = serializers.DateField(required=False, allow_null=True)
    justification = serializers.CharField(required=False, allow_blank=True)
    lines = PRLineInput(many=True)


class VarianceDecisionInput(serializers.Serializer):
    comment = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")


class PRDecisionInput(serializers.Serializer):
    comment = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")


class OrderFromRequestsInput(serializers.Serializer):
    request_ids = serializers.ListField(child=serializers.UUIDField(), min_length=1, max_length=50)
    supplier = TenantPrimaryKeyRelatedField(queryset=Supplier.objects.all())


class PRLineSerializer(serializers.ModelSerializer):
    product = serializers.SerializerMethodField()

    class Meta:
        model = PurchaseRequestLine
        fields = ["id", "line_no", "product", "description", "quantity", "estimated_unit_cost"]

    def get_product(self, obj: PurchaseRequestLine) -> dict[str, Any] | None:
        if obj.product is None:
            return None
        return {"id": str(obj.product.pk), "sku": obj.product.sku, "name": obj.product.name}


class PurchaseRequestSerializer(serializers.ModelSerializer):
    requested_by = serializers.SerializerMethodField()
    approved_by = serializers.SerializerMethodField()
    purchase_order = serializers.SerializerMethodField()
    estimated_total = serializers.SerializerMethodField()
    lines = PRLineSerializer(many=True, read_only=True)

    class Meta:
        model = PurchaseRequest
        fields = [
            "id",
            "number",
            "status",
            "source",
            "needed_by",
            "justification",
            "requested_by",
            "approved_by",
            "decided_at",
            "decision_comment",
            "purchase_order",
            "estimated_total",
            "lines",
            "created_at",
        ]

    def _user(self, u: Any) -> dict[str, Any] | None:
        return {"id": str(u.pk), "name": u.full_name or u.email} if u else None

    def get_requested_by(self, obj: PurchaseRequest) -> dict[str, Any] | None:
        return self._user(obj.requested_by)

    def get_approved_by(self, obj: PurchaseRequest) -> dict[str, Any] | None:
        return self._user(obj.approved_by)

    def get_purchase_order(self, obj: PurchaseRequest) -> dict[str, Any] | None:
        po = obj.purchase_order
        return {"id": str(po.pk), "number": po.number or "Draft PO"} if po else None

    def get_estimated_total(self, obj: PurchaseRequest) -> str:
        total = sum((ln.quantity * ln.estimated_unit_cost for ln in obj.lines.all()), Decimal(0))
        return str(total.quantize(Decimal("0.01")))
