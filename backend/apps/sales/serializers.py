from __future__ import annotations

from typing import Any

from rest_framework import serializers

from apps.crm.models import Customer
from apps.finance.models import PaymentMethod, TaxRate
from apps.inventory.models import Product, Warehouse
from apps.organizations.tenancy import TenantPrimaryKeyRelatedField

from .models import (
    CreditNote,
    CreditNoteLine,
    CustomerInvoice,
    CustomerInvoiceLine,
    CustomerPayment,
    CustomerPaymentAllocation,
    Delivery,
    DeliveryLine,
    Quotation,
    QuotationLine,
    SalesOrder,
    SalesOrderLine,
    SalesReturn,
    SalesReturnLine,
)
from .services import invoiceable_quantity


def _ref(obj: Any, label: str = "name") -> dict[str, Any] | None:
    if obj is None:
        return None
    return {"id": str(obj.pk), label: getattr(obj, label)}


def _product(p: Any) -> dict[str, Any] | None:
    return {"id": str(p.pk), "sku": p.sku, "name": p.name} if p else None


def _qty(**kw: Any) -> serializers.DecimalField:
    return serializers.DecimalField(max_digits=18, decimal_places=4, **kw)


# ------------------------------------------------------------------ orders
class SOLineInput(serializers.Serializer):
    product = TenantPrimaryKeyRelatedField(
        queryset=Product.objects.all(), required=False, allow_null=True
    )
    tax_rate = TenantPrimaryKeyRelatedField(
        queryset=TaxRate.objects.all(), required=False, allow_null=True
    )
    description = serializers.CharField(max_length=255, required=False, allow_blank=True)
    quantity = _qty()
    unit_price = _qty(required=False, allow_null=True)


class SOInput(serializers.Serializer):
    customer = TenantPrimaryKeyRelatedField(queryset=Customer.objects.all())
    warehouse = TenantPrimaryKeyRelatedField(
        queryset=Warehouse.objects.all(), required=False, allow_null=True
    )
    order_date = serializers.DateField(required=False, allow_null=True)
    expected_delivery_date = serializers.DateField(required=False, allow_null=True)
    customer_reference = serializers.CharField(max_length=100, required=False, allow_blank=True)
    notes = serializers.CharField(required=False, allow_blank=True)
    lines = SOLineInput(many=True)


class SOLineSerializer(serializers.ModelSerializer):
    product = serializers.SerializerMethodField()
    tax_rate = serializers.SerializerMethodField()
    quantity_invoiceable = serializers.SerializerMethodField()

    class Meta:
        model = SalesOrderLine
        fields = [
            "id",
            "line_no",
            "product",
            "description",
            "quantity",
            "unit_price",
            "tax_rate",
            "tax_percent",
            "subtotal",
            "tax_amount",
            "total",
            "is_stock",
            "quantity_delivered",
            "quantity_returned",
            "quantity_invoiced",
            "quantity_invoiceable",
        ]

    def get_product(self, obj: SalesOrderLine) -> dict[str, Any] | None:
        return _product(obj.product)

    def get_tax_rate(self, obj: SalesOrderLine) -> dict[str, Any] | None:
        return _ref(obj.tax_rate)

    def get_quantity_invoiceable(self, obj: SalesOrderLine) -> str:
        return str(max(invoiceable_quantity(obj), 0))


class SOListSerializer(serializers.ModelSerializer):
    customer = serializers.SerializerMethodField()

    class Meta:
        model = SalesOrder
        fields = [
            "id",
            "number",
            "customer",
            "status",
            "order_date",
            "expected_delivery_date",
            "customer_reference",
            "subtotal",
            "tax_total",
            "grand_total",
            "created_at",
        ]

    def get_customer(self, obj: SalesOrder) -> dict[str, Any] | None:
        return _ref(obj.customer)


# ------------------------------------------------------------------ quotations
class QuotationInput(serializers.Serializer):
    customer = TenantPrimaryKeyRelatedField(queryset=Customer.objects.all())
    warehouse = TenantPrimaryKeyRelatedField(
        queryset=Warehouse.objects.all(), required=False, allow_null=True
    )
    quote_date = serializers.DateField(required=False, allow_null=True)
    valid_until = serializers.DateField(required=False, allow_null=True)
    customer_reference = serializers.CharField(max_length=100, required=False, allow_blank=True)
    notes = serializers.CharField(required=False, allow_blank=True)
    lines = SOLineInput(many=True)


class QuotationLineSerializer(serializers.ModelSerializer):
    product = serializers.SerializerMethodField()
    tax_rate = serializers.SerializerMethodField()

    class Meta:
        model = QuotationLine
        fields = [
            "id",
            "line_no",
            "product",
            "description",
            "quantity",
            "unit_price",
            "tax_rate",
            "tax_percent",
            "subtotal",
            "tax_amount",
            "total",
        ]

    def get_product(self, obj: QuotationLine) -> dict[str, Any] | None:
        return _product(obj.product)

    def get_tax_rate(self, obj: QuotationLine) -> dict[str, Any] | None:
        return _ref(obj.tax_rate)


class QuotationListSerializer(serializers.ModelSerializer):
    customer = serializers.SerializerMethodField()
    sales_order = serializers.SerializerMethodField()

    class Meta:
        model = Quotation
        fields = [
            "id",
            "number",
            "customer",
            "status",
            "quote_date",
            "valid_until",
            "customer_reference",
            "subtotal",
            "tax_total",
            "grand_total",
            "sales_order",
            "created_at",
        ]

    def get_customer(self, obj: Quotation) -> dict[str, Any] | None:
        return _ref(obj.customer)

    def get_sales_order(self, obj: Quotation) -> dict[str, Any] | None:
        so = obj.sales_order
        return {"id": str(so.pk), "number": so.number, "status": so.status} if so else None


class QuotationDetailSerializer(QuotationListSerializer):
    warehouse = serializers.SerializerMethodField()
    salesperson = serializers.SerializerMethodField()
    lines = QuotationLineSerializer(many=True, read_only=True)

    class Meta(QuotationListSerializer.Meta):
        fields = [
            *QuotationListSerializer.Meta.fields,
            "warehouse",
            "salesperson",
            "notes",
            "sent_at",
            "decided_at",
            "lines",
        ]

    def get_warehouse(self, obj: Quotation) -> dict[str, Any] | None:
        return _ref(obj.warehouse)

    def get_salesperson(self, obj: Quotation) -> dict[str, Any] | None:
        return _ref(obj.salesperson, "full_name")


class SODetailSerializer(SOListSerializer):
    warehouse = serializers.SerializerMethodField()
    salesperson = serializers.SerializerMethodField()
    lines = SOLineSerializer(many=True, read_only=True)
    deliveries = serializers.SerializerMethodField()
    invoices = serializers.SerializerMethodField()
    returns = serializers.SerializerMethodField()

    class Meta(SOListSerializer.Meta):
        fields = [
            *SOListSerializer.Meta.fields,
            "warehouse",
            "salesperson",
            "notes",
            "lines",
            "deliveries",
            "invoices",
            "returns",
            "source_quotation",
        ]

    source_quotation = serializers.SerializerMethodField()

    def get_source_quotation(self, obj: SalesOrder) -> dict[str, Any] | None:
        q = Quotation.objects.filter(sales_order=obj).only("id", "number").first()
        return {"id": str(q.pk), "number": q.number} if q else None

    def get_warehouse(self, obj: SalesOrder) -> dict[str, Any] | None:
        return _ref(obj.warehouse)

    def get_salesperson(self, obj: SalesOrder) -> dict[str, Any] | None:
        return _ref(obj.salesperson, "full_name")

    def get_deliveries(self, obj: SalesOrder) -> list[dict[str, Any]]:
        qs = obj.deliveries.prefetch_related("lines__product").select_related("journal_entry")
        return DeliverySerializer(qs, many=True).data  # type: ignore[return-value]

    def get_invoices(self, obj: SalesOrder) -> list[dict[str, Any]]:
        return [
            {
                "id": str(i.pk),
                "number": i.number,
                "status": i.status,
                "grand_total": str(i.grand_total),
                "payment_status": i.payment_status,
            }
            for i in obj.invoices.all()
        ]

    def get_returns(self, obj: SalesOrder) -> list[dict[str, Any]]:
        return [
            {
                "id": str(r.pk),
                "number": r.number,
                "status": r.status,
                "return_date": r.return_date,
                "value_total": str(r.value_total),
            }
            for r in obj.returns.all()
        ]


# ------------------------------------------------------------------ deliveries
class DeliverLineInput(serializers.Serializer):
    order_line = TenantPrimaryKeyRelatedField(queryset=SalesOrderLine.objects.all())
    quantity = _qty(min_value=0)


class DeliverInput(serializers.Serializer):
    delivery_date = serializers.DateField(required=False, allow_null=True)
    warehouse = TenantPrimaryKeyRelatedField(
        queryset=Warehouse.objects.all(), required=False, allow_null=True
    )
    notes = serializers.CharField(required=False, allow_blank=True)
    lines = DeliverLineInput(many=True)


class DeliveryLineSerializer(serializers.ModelSerializer):
    product = serializers.SerializerMethodField()

    class Meta:
        model = DeliveryLine
        fields = [
            "id",
            "order_line",
            "product",
            "quantity",
            "unit_cost",
            "cost_total",
            "quantity_returned",
            "value_returned",
        ]

    def get_product(self, obj: DeliveryLine) -> dict[str, Any] | None:
        return _product(obj.product)


class DeliverySerializer(serializers.ModelSerializer):
    lines = DeliveryLineSerializer(many=True, read_only=True)
    sales_order = serializers.SerializerMethodField()
    warehouse = serializers.SerializerMethodField()
    journal_entry = serializers.SerializerMethodField()

    class Meta:
        model = Delivery
        fields = [
            "id",
            "number",
            "status",
            "sales_order",
            "warehouse",
            "delivery_date",
            "notes",
            "cost_total",
            "journal_entry",
            "posted_at",
            "lines",
        ]

    def get_sales_order(self, obj: Delivery) -> dict[str, Any]:
        so = obj.sales_order
        return {"id": str(so.pk), "number": so.number, "customer": _ref(so.customer)}

    def get_warehouse(self, obj: Delivery) -> dict[str, Any] | None:
        return _ref(obj.warehouse)

    def get_journal_entry(self, obj: Delivery) -> dict[str, Any] | None:
        return _ref(obj.journal_entry, "number")


# ------------------------------------------------------------------ returns
class ReturnLineInput(serializers.Serializer):
    delivery_line = TenantPrimaryKeyRelatedField(queryset=DeliveryLine.objects.all())
    quantity = _qty(min_value=0)


class ReturnInput(serializers.Serializer):
    return_date = serializers.DateField(required=False, allow_null=True)
    warehouse = TenantPrimaryKeyRelatedField(
        queryset=Warehouse.objects.all(), required=False, allow_null=True
    )
    reason = serializers.CharField(max_length=255)
    lines = ReturnLineInput(many=True)


class ReturnLineSerializer(serializers.ModelSerializer):
    product = serializers.SerializerMethodField()

    class Meta:
        model = SalesReturnLine
        fields = ["id", "delivery_line", "product", "quantity", "unit_cost", "value"]

    def get_product(self, obj: SalesReturnLine) -> dict[str, Any] | None:
        return _product(obj.product)


class SalesReturnSerializer(serializers.ModelSerializer):
    lines = ReturnLineSerializer(many=True, read_only=True)
    sales_order = serializers.SerializerMethodField()
    delivery = serializers.SerializerMethodField()
    journal_entry = serializers.SerializerMethodField()

    class Meta:
        model = SalesReturn
        fields = [
            "id",
            "number",
            "status",
            "sales_order",
            "delivery",
            "return_date",
            "reason",
            "value_total",
            "journal_entry",
            "posted_at",
            "lines",
        ]

    def get_sales_order(self, obj: SalesReturn) -> dict[str, Any]:
        so = obj.sales_order
        return {"id": str(so.pk), "number": so.number, "customer": _ref(so.customer)}

    def get_delivery(self, obj: SalesReturn) -> dict[str, Any] | None:
        return _ref(obj.delivery, "number")

    def get_journal_entry(self, obj: SalesReturn) -> dict[str, Any] | None:
        return _ref(obj.journal_entry, "number")


# ------------------------------------------------------------------ invoices
class InvoiceLineInput(serializers.Serializer):
    order_line = TenantPrimaryKeyRelatedField(
        queryset=SalesOrderLine.objects.all(), required=False, allow_null=True
    )
    product = TenantPrimaryKeyRelatedField(
        queryset=Product.objects.all(), required=False, allow_null=True
    )
    tax_rate = TenantPrimaryKeyRelatedField(
        queryset=TaxRate.objects.all(), required=False, allow_null=True
    )
    description = serializers.CharField(max_length=255, required=False, allow_blank=True)
    quantity = _qty()
    unit_price = _qty(required=False, allow_null=True)


class InvoiceInput(serializers.Serializer):
    customer = TenantPrimaryKeyRelatedField(queryset=Customer.objects.all())
    sales_order = TenantPrimaryKeyRelatedField(
        queryset=SalesOrder.objects.all(), required=False, allow_null=True
    )
    invoice_date = serializers.DateField(required=False, allow_null=True)
    due_date = serializers.DateField(required=False, allow_null=True)
    customer_reference = serializers.CharField(max_length=100, required=False, allow_blank=True)
    notes = serializers.CharField(required=False, allow_blank=True)
    lines = InvoiceLineInput(many=True)


class InvoiceFromOrderInput(serializers.Serializer):
    invoice_date = serializers.DateField(required=False, allow_null=True)
    due_date = serializers.DateField(required=False, allow_null=True)
    customer_reference = serializers.CharField(max_length=100, required=False, allow_blank=True)


class InvoiceLineSerializer(serializers.ModelSerializer):
    product = serializers.SerializerMethodField()
    tax_rate = serializers.SerializerMethodField()

    class Meta:
        model = CustomerInvoiceLine
        fields = [
            "id",
            "line_no",
            "order_line",
            "product",
            "description",
            "quantity",
            "unit_price",
            "tax_rate",
            "tax_percent",
            "subtotal",
            "tax_amount",
            "total",
            "quantity_credited",
        ]

    def get_product(self, obj: CustomerInvoiceLine) -> dict[str, Any] | None:
        return _product(obj.product)

    def get_tax_rate(self, obj: CustomerInvoiceLine) -> dict[str, Any] | None:
        return _ref(obj.tax_rate)


class InvoiceListSerializer(serializers.ModelSerializer):
    customer = serializers.SerializerMethodField()
    sales_order = serializers.SerializerMethodField()
    amount_due = serializers.DecimalField(max_digits=18, decimal_places=2, read_only=True)

    class Meta:
        model = CustomerInvoice
        fields = [
            "id",
            "number",
            "customer",
            "sales_order",
            "status",
            "invoice_date",
            "due_date",
            "customer_reference",
            "subtotal",
            "tax_total",
            "grand_total",
            "amount_paid",
            "amount_credited",
            "amount_due",
            "payment_status",
            "created_at",
        ]

    def get_customer(self, obj: CustomerInvoice) -> dict[str, Any] | None:
        return _ref(obj.customer)

    def get_sales_order(self, obj: CustomerInvoice) -> dict[str, Any] | None:
        return _ref(obj.sales_order, "number")


class InvoiceDetailSerializer(InvoiceListSerializer):
    lines = InvoiceLineSerializer(many=True, read_only=True)
    journal_entry = serializers.SerializerMethodField()
    payments = serializers.SerializerMethodField()
    credit_notes = serializers.SerializerMethodField()

    class Meta(InvoiceListSerializer.Meta):
        fields = [
            *InvoiceListSerializer.Meta.fields,
            "notes",
            "journal_entry",
            "posted_at",
            "lines",
            "payments",
            "credit_notes",
        ]

    def get_journal_entry(self, obj: CustomerInvoice) -> dict[str, Any] | None:
        return _ref(obj.journal_entry, "number")

    def get_payments(self, obj: CustomerInvoice) -> list[dict[str, Any]]:
        return [
            {
                "id": str(a.payment_id),
                "number": a.payment.number,
                "payment_date": a.payment.payment_date,
                "amount": str(a.amount),
            }
            for a in obj.allocations.select_related("payment")
        ]

    def get_credit_notes(self, obj: CustomerInvoice) -> list[dict[str, Any]]:
        return [
            {
                "id": str(c.pk),
                "number": c.number,
                "status": c.status,
                "credit_date": c.credit_date,
                "reason": c.reason,
                "grand_total": str(c.grand_total),
            }
            for c in obj.credit_notes.all()
        ]


# ------------------------------------------------------------------ credit notes
class CreditLineInput(serializers.Serializer):
    invoice_line = TenantPrimaryKeyRelatedField(queryset=CustomerInvoiceLine.objects.all())
    quantity = _qty(min_value=0)


class CreditInput(serializers.Serializer):
    credit_date = serializers.DateField(required=False, allow_null=True)
    reason = serializers.CharField(max_length=255)
    lines = CreditLineInput(many=True)


class CreditNoteLineSerializer(serializers.ModelSerializer):
    class Meta:
        model = CreditNoteLine
        fields = [
            "id",
            "invoice_line",
            "quantity",
            "unit_price",
            "tax_percent",
            "subtotal",
            "tax_amount",
            "total",
        ]


class CreditNoteSerializer(serializers.ModelSerializer):
    lines = CreditNoteLineSerializer(many=True, read_only=True)
    invoice = serializers.SerializerMethodField()
    customer = serializers.SerializerMethodField()
    journal_entry = serializers.SerializerMethodField()

    class Meta:
        model = CreditNote
        fields = [
            "id",
            "number",
            "status",
            "invoice",
            "customer",
            "credit_date",
            "reason",
            "subtotal",
            "tax_total",
            "grand_total",
            "journal_entry",
            "posted_at",
            "lines",
        ]

    def get_invoice(self, obj: CreditNote) -> dict[str, Any] | None:
        return _ref(obj.invoice, "number")

    def get_customer(self, obj: CreditNote) -> dict[str, Any] | None:
        return _ref(obj.customer)

    def get_journal_entry(self, obj: CreditNote) -> dict[str, Any] | None:
        return _ref(obj.journal_entry, "number")


# ------------------------------------------------------------------ payments
class InvoiceAllocationInput(serializers.Serializer):
    invoice = TenantPrimaryKeyRelatedField(queryset=CustomerInvoice.objects.all())
    amount = serializers.DecimalField(max_digits=18, decimal_places=2, min_value=0)


class CustomerPaymentInput(serializers.Serializer):
    customer = TenantPrimaryKeyRelatedField(queryset=Customer.objects.all())
    payment_method = TenantPrimaryKeyRelatedField(queryset=PaymentMethod.objects.all())
    amount = serializers.DecimalField(max_digits=18, decimal_places=2)
    payment_date = serializers.DateField(required=False, allow_null=True)
    reference = serializers.CharField(max_length=100, required=False, allow_blank=True)
    notes = serializers.CharField(required=False, allow_blank=True)
    allocations = InvoiceAllocationInput(many=True)


class InvoiceAllocationSerializer(serializers.ModelSerializer):
    invoice = serializers.SerializerMethodField()

    class Meta:
        model = CustomerPaymentAllocation
        fields = ["id", "invoice", "amount"]

    def get_invoice(self, obj: CustomerPaymentAllocation) -> dict[str, Any] | None:
        return _ref(obj.invoice, "number")


class CustomerPaymentSerializer(serializers.ModelSerializer):
    customer = serializers.SerializerMethodField()
    payment_method = serializers.SerializerMethodField()
    journal_entry = serializers.SerializerMethodField()
    allocations = InvoiceAllocationSerializer(many=True, read_only=True)

    class Meta:
        model = CustomerPayment
        fields = [
            "id",
            "number",
            "customer",
            "payment_date",
            "payment_method",
            "amount",
            "reference",
            "notes",
            "journal_entry",
            "allocations",
            "created_at",
        ]

    def get_customer(self, obj: CustomerPayment) -> dict[str, Any] | None:
        return _ref(obj.customer)

    def get_payment_method(self, obj: CustomerPayment) -> dict[str, Any] | None:
        return _ref(obj.payment_method)

    def get_journal_entry(self, obj: CustomerPayment) -> dict[str, Any] | None:
        return _ref(obj.journal_entry, "number")
