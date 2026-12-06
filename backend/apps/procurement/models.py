"""
Procurement: suppliers, purchase orders, goods receipts, supplier bills, payments.

Flow and accounting (DATABASE_SCHEMA §8.4):

    PO (no accounting) -> goods receipt: Dr Inventory / Cr GRNI at PO cost
                       -> supplier bill: Dr GRNI (+ expense, + input tax) / Cr AP
                       -> supplier payment: Dr AP / Cr bank or cash

Quantities received and billed are tracked on the lines, so partial receipts
and partial bills work, and a bill can never cover more than was received
(three-way match, PRC-07).
"""

from __future__ import annotations

from django.db import models
from django.db.models import Q

from apps.core.documents import PaymentStatus, money_field, unit_field
from apps.organizations.tenancy import TenantModel


class Supplier(TenantModel):
    code = models.CharField(max_length=30)
    name = models.CharField(max_length=255)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=50, blank=True)
    tax_id = models.CharField(max_length=100, blank=True)
    address = models.TextField(blank=True)
    contact_name = models.CharField(max_length=255, blank=True)
    payment_terms_days = models.PositiveSmallIntegerField(default=0)
    notes = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "code"], name="supplier_org_code_uniq")
        ]

    def __str__(self) -> str:
        return self.name


class POStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    CONFIRMED = "confirmed", "Confirmed"
    CLOSED = "closed", "Closed"
    CANCELLED = "cancelled", "Cancelled"


class PurchaseOrder(TenantModel):
    number = models.CharField(max_length=40, blank=True)  # assigned on confirm
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="purchase_orders")
    warehouse = models.ForeignKey("inventory.Warehouse", on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=20, choices=POStatus.choices, default=POStatus.DRAFT)
    order_date = models.DateField()
    expected_date = models.DateField(null=True, blank=True)
    supplier_reference = models.CharField(max_length=100, blank=True)
    notes = models.TextField(blank=True)
    subtotal = money_field()
    tax_total = money_field()
    grand_total = money_field()
    confirmed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-order_date", "-created_at"]
        constraints = [
            models.CheckConstraint(condition=Q(status__in=POStatus.values), name="po_status_valid"),
            models.UniqueConstraint(
                fields=["organization", "number"], condition=~Q(number=""), name="po_number_uniq"
            ),
        ]

    def __str__(self) -> str:
        return self.number or "Draft PO"


class PurchaseOrderLine(TenantModel):
    order = models.ForeignKey(PurchaseOrder, on_delete=models.CASCADE, related_name="lines")
    line_no = models.PositiveSmallIntegerField()
    product = models.ForeignKey(
        "inventory.Product", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    description = models.CharField(max_length=255, blank=True)
    expense_account = models.ForeignKey(
        "finance.Account", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    quantity = unit_field()
    unit_cost = unit_field()
    tax_rate = models.ForeignKey(
        "finance.TaxRate", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    tax_percent = unit_field(
        default=0
    )  # copied from tax_rate when saved: later rate edits don't change old docs
    subtotal = money_field()
    tax_amount = money_field()
    total = money_field()
    quantity_received = unit_field(default=0)
    quantity_billed = unit_field(default=0)

    class Meta:
        ordering = ["line_no"]
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gt=0, unit_cost__gte=0), name="poline_qty_cost_valid"
            ),
            models.CheckConstraint(
                condition=Q(quantity_received__gte=0, quantity_received__lte=models.F("quantity")),
                name="poline_received_le_ordered",
            ),
            models.CheckConstraint(condition=Q(quantity_billed__gte=0), name="poline_billed_ge_0"),
        ]


class ReceiptStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    POSTED = "posted", "Posted"
    CANCELLED = "cancelled", "Cancelled"


class GoodsReceipt(TenantModel):
    number = models.CharField(max_length=40, blank=True)
    purchase_order = models.ForeignKey(
        PurchaseOrder, on_delete=models.PROTECT, related_name="receipts"
    )
    warehouse = models.ForeignKey("inventory.Warehouse", on_delete=models.PROTECT, related_name="+")
    status = models.CharField(
        max_length=20, choices=ReceiptStatus.choices, default=ReceiptStatus.DRAFT
    )
    receipt_date = models.DateField()
    supplier_delivery_note = models.CharField(max_length=100, blank=True)
    notes = models.TextField(blank=True)
    journal_entry = models.ForeignKey(
        "finance.JournalEntry", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    posted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-receipt_date", "-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=ReceiptStatus.values), name="grn_status_valid"
            ),
            models.UniqueConstraint(
                fields=["organization", "number"], condition=~Q(number=""), name="grn_number_uniq"
            ),
        ]

    def __str__(self) -> str:
        return self.number or "Draft receipt"


class GoodsReceiptLine(TenantModel):
    receipt = models.ForeignKey(GoodsReceipt, on_delete=models.CASCADE, related_name="lines")
    order_line = models.ForeignKey(
        PurchaseOrderLine, on_delete=models.PROTECT, related_name="receipt_lines"
    )
    product = models.ForeignKey("inventory.Product", on_delete=models.PROTECT, related_name="+")
    quantity = unit_field()
    unit_cost = unit_field(default=0)  # PO unit cost at receipt
    value = money_field()  # receipt value posted to Inventory / GRNI
    quantity_billed = unit_field(default=0)
    value_billed = money_field()  # GRNI already cleared by bills

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gt=0), name="grnline_qty_gt_0"),
            models.CheckConstraint(
                condition=Q(quantity_billed__gte=0, quantity_billed__lte=models.F("quantity")),
                name="grnline_billed_le_received",
            ),
        ]


class BillStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    POSTED = "posted", "Posted"
    CANCELLED = "cancelled", "Cancelled"


class VarianceStatus(models.TextChoices):
    """Purchase price variance state of a bill (decision D11)."""

    NONE = "none", "No variance"
    WITHIN_TOLERANCE = "within_tolerance", "Within tolerance"
    PENDING_APPROVAL = "pending_approval", "Awaiting approval"
    APPROVED = "approved", "Approved"
    REJECTED = "rejected", "Rejected"


class SupplierBill(TenantModel):
    number = models.CharField(max_length=40, blank=True)
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="bills")
    purchase_order = models.ForeignKey(
        PurchaseOrder, null=True, blank=True, on_delete=models.PROTECT, related_name="bills"
    )
    supplier_reference = models.CharField(
        max_length=100, blank=True
    )  # the supplier's own invoice number
    status = models.CharField(max_length=20, choices=BillStatus.choices, default=BillStatus.DRAFT)
    bill_date = models.DateField()
    due_date = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True)
    subtotal = money_field()
    tax_total = money_field()
    grand_total = money_field()
    amount_paid = money_field()
    payment_status = models.CharField(
        max_length=20, choices=PaymentStatus.choices, default=PaymentStatus.UNPAID
    )
    journal_entry = models.ForeignKey(
        "finance.JournalEntry", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    posted_at = models.DateTimeField(null=True, blank=True)
    # D11: price variance against the goods receipt cost, and its approval.
    variance_status = models.CharField(
        max_length=20, choices=VarianceStatus.choices, default=VarianceStatus.NONE
    )
    price_variance_total = money_field()
    variance_decided_by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    variance_decided_at = models.DateTimeField(null=True, blank=True)
    variance_comment = models.TextField(blank=True)

    class Meta:
        ordering = ["-bill_date", "-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=BillStatus.values), name="bill_status_valid"
            ),
            models.CheckConstraint(
                condition=Q(variance_status__in=VarianceStatus.values),
                name="bill_variance_status_valid",
            ),
            models.CheckConstraint(
                condition=Q(amount_paid__gte=0, amount_paid__lte=models.F("grand_total")),
                name="bill_paid_le_total",
            ),
            models.UniqueConstraint(
                fields=["organization", "number"], condition=~Q(number=""), name="bill_number_uniq"
            ),
        ]

    def __str__(self) -> str:
        return self.number or "Draft bill"

    @property
    def amount_due(self):  # type: ignore[no-untyped-def]
        return self.grand_total - self.amount_paid


class SupplierBillLine(TenantModel):
    bill = models.ForeignKey(SupplierBill, on_delete=models.CASCADE, related_name="lines")
    line_no = models.PositiveSmallIntegerField()
    receipt_line = models.ForeignKey(
        GoodsReceiptLine, null=True, blank=True, on_delete=models.PROTECT, related_name="bill_lines"
    )
    order_line = models.ForeignKey(
        PurchaseOrderLine,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="bill_lines",
    )
    product = models.ForeignKey(
        "inventory.Product", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    expense_account = models.ForeignKey(
        "finance.Account", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    description = models.CharField(max_length=255, blank=True)
    quantity = unit_field()
    unit_cost = unit_field()
    tax_rate = models.ForeignKey(
        "finance.TaxRate", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    tax_percent = unit_field(default=0)
    subtotal = money_field()
    tax_amount = money_field()
    total = money_field()
    # D11 (receipt lines only): variance = billed value - receipt value of the billed quantity.
    receipt_unit_cost = unit_field(null=True, blank=True)
    variance_amount = money_field()
    variance_percent = unit_field(null=True, blank=True)  # null when the receipt cost is 0
    variance_to_inventory = money_field()  # set at posting: on-hand share
    variance_to_ppv = money_field()  # set at posting: sold/consumed share (+ rounding)

    class Meta:
        ordering = ["line_no"]
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gt=0, unit_cost__gte=0), name="billline_qty_cost_valid"
            ),
            # A line is either a received stock line or an expense line.
            models.CheckConstraint(
                condition=Q(receipt_line__isnull=False) | Q(expense_account__isnull=False),
                name="billline_receipt_or_expense",
            ),
        ]


class SupplierPayment(TenantModel):
    number = models.CharField(max_length=40)
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="payments")
    payment_date = models.DateField()
    payment_method = models.ForeignKey(
        "finance.PaymentMethod", on_delete=models.PROTECT, related_name="+"
    )
    amount = money_field()
    reference = models.CharField(max_length=100, blank=True)
    notes = models.TextField(blank=True)
    journal_entry = models.ForeignKey(
        "finance.JournalEntry", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        ordering = ["-payment_date", "-created_at"]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="suppay_amount_gt_0"),
            models.UniqueConstraint(fields=["organization", "number"], name="suppay_number_uniq"),
        ]

    def __str__(self) -> str:
        return self.number


class SupplierPaymentAllocation(TenantModel):
    payment = models.ForeignKey(
        SupplierPayment, on_delete=models.CASCADE, related_name="allocations"
    )
    bill = models.ForeignKey(SupplierBill, on_delete=models.PROTECT, related_name="allocations")
    amount = money_field()

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="suppayalloc_amount_gt_0"),
            models.UniqueConstraint(fields=["payment", "bill"], name="suppayalloc_once_per_bill"),
        ]


# ------------------------------------------------------------------ purchase requests
class PRStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    SUBMITTED = "submitted", "Submitted"
    APPROVED = "approved", "Approved"
    REJECTED = "rejected", "Rejected"
    ORDERED = "ordered", "Ordered"


class PurchaseRequest(TenantModel):
    """An internal request to buy something. Approval happens in SmartBiz (not by
    email link) so it is always audited; approved requests become purchase orders."""

    number = models.CharField(max_length=40)
    requested_by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    status = models.CharField(max_length=20, choices=PRStatus.choices, default=PRStatus.DRAFT)
    needed_by = models.DateField(null=True, blank=True)
    justification = models.TextField(blank=True)
    source = models.CharField(max_length=20, default="manual")  # manual | automation
    approved_by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_comment = models.CharField(max_length=500, blank=True)
    purchase_order = models.ForeignKey(
        PurchaseOrder, null=True, blank=True, on_delete=models.SET_NULL, related_name="requests"
    )

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(condition=Q(status__in=PRStatus.values), name="pr_status_valid"),
            models.UniqueConstraint(fields=["organization", "number"], name="pr_number_uniq"),
        ]

    def __str__(self) -> str:
        return self.number


class PurchaseRequestLine(TenantModel):
    request = models.ForeignKey(PurchaseRequest, on_delete=models.CASCADE, related_name="lines")
    line_no = models.PositiveSmallIntegerField()
    product = models.ForeignKey(
        "inventory.Product", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    description = models.CharField(max_length=255, blank=True)
    quantity = unit_field()
    estimated_unit_cost = unit_field(default=0)

    class Meta:
        ordering = ["line_no"]
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gt=0, estimated_unit_cost__gte=0), name="prline_qty_valid"
            ),
        ]
