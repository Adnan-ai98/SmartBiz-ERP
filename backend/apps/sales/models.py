"""
Sales: quotations, orders, deliveries, invoices, customer payments, returns and credit notes.

Where the accounting happens (decision D12, cost side approved):

    delivery (full or partial)  -> Dr COGS / Cr Inventory, at average cost when issued
    invoice                     -> Dr AR / Cr Revenue, Cr Tax Payable (never touches stock)
    payment                     -> Dr bank or cash / Cr AR
    return (goods come back)    -> Dr Inventory / Cr COGS, at the original issue cost
    credit note (money back)    -> Dr Revenue, Dr Tax Payable / Cr AR

Order lines track delivered, invoiced (net of credit notes) and returned
quantities; every limit is checked after locking the lines.
"""

from __future__ import annotations

from django.db import models
from django.db.models import F, Q

from apps.core.documents import PaymentStatus, money_field, unit_field
from apps.organizations.tenancy import TenantModel


class SOStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    CONFIRMED = "confirmed", "Confirmed"
    CLOSED = "closed", "Closed"
    CANCELLED = "cancelled", "Cancelled"


class SalesOrder(TenantModel):
    number = models.CharField(max_length=40, blank=True)
    customer = models.ForeignKey("crm.Customer", on_delete=models.PROTECT, related_name="+")
    warehouse = models.ForeignKey("inventory.Warehouse", on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=20, choices=SOStatus.choices, default=SOStatus.DRAFT)
    order_date = models.DateField()
    expected_delivery_date = models.DateField(null=True, blank=True)
    customer_reference = models.CharField(max_length=100, blank=True)
    notes = models.TextField(blank=True)
    subtotal = money_field()
    tax_total = money_field()
    grand_total = money_field()
    salesperson = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    confirmed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-order_date", "-created_at"]
        # Matches the default list ordering so a page is an index range scan (NFR-07).
        indexes = [
            models.Index(fields=["organization", "-order_date", "-created_at"], name="so_list_idx")
        ]
        constraints = [
            models.CheckConstraint(condition=Q(status__in=SOStatus.values), name="so_status_valid"),
            models.UniqueConstraint(
                fields=["organization", "number"], condition=~Q(number=""), name="so_number_uniq"
            ),
        ]

    def __str__(self) -> str:
        return self.number or "Draft order"


class SalesOrderLine(TenantModel):
    order = models.ForeignKey(SalesOrder, on_delete=models.CASCADE, related_name="lines")
    line_no = models.PositiveSmallIntegerField()
    product = models.ForeignKey(
        "inventory.Product", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    description = models.CharField(max_length=255, blank=True)
    quantity = unit_field()
    unit_price = unit_field()
    tax_rate = models.ForeignKey(
        "finance.TaxRate", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    tax_percent = unit_field(default=0)
    subtotal = money_field()
    tax_amount = money_field()
    total = money_field()
    is_stock = models.BooleanField(
        default=False
    )  # snapshot: product was a stocked item when ordered
    quantity_delivered = unit_field(default=0)
    quantity_returned = unit_field(default=0)
    quantity_invoiced = unit_field(default=0)  # net of credit notes

    class Meta:
        ordering = ["line_no"]
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gt=0, unit_price__gte=0), name="soline_qty_price_valid"
            ),
            models.CheckConstraint(
                condition=Q(quantity_delivered__gte=0, quantity_delivered__lte=F("quantity")),
                name="soline_delivered_le_ordered",
            ),
            models.CheckConstraint(
                condition=Q(
                    quantity_returned__gte=0, quantity_returned__lte=F("quantity_delivered")
                ),
                name="soline_returned_le_delivered",
            ),
            models.CheckConstraint(
                condition=Q(quantity_invoiced__gte=0, quantity_invoiced__lte=F("quantity")),
                name="soline_invoiced_le_ordered",
            ),
        ]


class DocStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    POSTED = "posted", "Posted"
    CANCELLED = "cancelled", "Cancelled"


class Delivery(TenantModel):
    number = models.CharField(max_length=40, blank=True)
    sales_order = models.ForeignKey(SalesOrder, on_delete=models.PROTECT, related_name="deliveries")
    warehouse = models.ForeignKey("inventory.Warehouse", on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=20, choices=DocStatus.choices, default=DocStatus.DRAFT)
    delivery_date = models.DateField()
    notes = models.TextField(blank=True)
    cost_total = money_field()  # COGS posted for this delivery
    journal_entry = models.ForeignKey(
        "finance.JournalEntry", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    posted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-delivery_date", "-created_at"]
        verbose_name_plural = "deliveries"
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=DocStatus.values), name="delivery_status_valid"
            ),
            models.UniqueConstraint(
                fields=["organization", "number"],
                condition=~Q(number=""),
                name="delivery_number_uniq",
            ),
        ]

    def __str__(self) -> str:
        return self.number or "Draft delivery"


class DeliveryLine(TenantModel):
    delivery = models.ForeignKey(Delivery, on_delete=models.CASCADE, related_name="lines")
    order_line = models.ForeignKey(
        SalesOrderLine, on_delete=models.PROTECT, related_name="delivery_lines"
    )
    product = models.ForeignKey("inventory.Product", on_delete=models.PROTECT, related_name="+")
    quantity = unit_field()
    unit_cost = unit_field(default=0)  # average cost at the moment of issue
    cost_total = money_field()
    quantity_returned = unit_field(default=0)
    value_returned = money_field()

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gt=0), name="dline_qty_gt_0"),
            models.CheckConstraint(
                condition=Q(quantity_returned__gte=0, quantity_returned__lte=F("quantity")),
                name="dline_returned_le_delivered",
            ),
        ]


class CustomerInvoice(TenantModel):
    number = models.CharField(max_length=40, blank=True)
    customer = models.ForeignKey("crm.Customer", on_delete=models.PROTECT, related_name="+")
    sales_order = models.ForeignKey(
        SalesOrder, null=True, blank=True, on_delete=models.PROTECT, related_name="invoices"
    )
    status = models.CharField(max_length=20, choices=DocStatus.choices, default=DocStatus.DRAFT)
    invoice_date = models.DateField()
    due_date = models.DateField(null=True, blank=True)
    customer_reference = models.CharField(max_length=100, blank=True)
    notes = models.TextField(blank=True)
    subtotal = money_field()
    tax_total = money_field()
    grand_total = money_field()
    amount_paid = money_field()
    amount_credited = money_field()
    payment_status = models.CharField(
        max_length=20, choices=PaymentStatus.choices, default=PaymentStatus.UNPAID
    )
    journal_entry = models.ForeignKey(
        "finance.JournalEntry", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    posted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-invoice_date", "-created_at"]
        indexes = [
            models.Index(
                fields=["organization", "-invoice_date", "-created_at"], name="invoice_list_idx"
            ),
            models.Index(fields=["organization", "status", "due_date"], name="invoice_open_idx"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=DocStatus.values), name="invoice_status_valid"
            ),
            models.CheckConstraint(
                condition=Q(amount_paid__gte=0, amount_credited__gte=0)
                & Q(amount_paid__lte=F("grand_total") - F("amount_credited")),
                name="invoice_settled_le_total",
            ),
            models.UniqueConstraint(
                fields=["organization", "number"],
                condition=~Q(number=""),
                name="invoice_number_uniq",
            ),
        ]

    def __str__(self) -> str:
        return self.number or "Draft invoice"

    @property
    def amount_due(self):  # type: ignore[no-untyped-def]
        return self.grand_total - self.amount_credited - self.amount_paid


class CustomerInvoiceLine(TenantModel):
    invoice = models.ForeignKey(CustomerInvoice, on_delete=models.CASCADE, related_name="lines")
    line_no = models.PositiveSmallIntegerField()
    order_line = models.ForeignKey(
        SalesOrderLine,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="invoice_lines",
    )
    product = models.ForeignKey(
        "inventory.Product", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    description = models.CharField(max_length=255, blank=True)
    quantity = unit_field()
    unit_price = unit_field()
    tax_rate = models.ForeignKey(
        "finance.TaxRate", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    tax_percent = unit_field(default=0)
    subtotal = money_field()
    tax_amount = money_field()
    total = money_field()
    quantity_credited = unit_field(default=0)

    class Meta:
        ordering = ["line_no"]
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gt=0, unit_price__gte=0), name="invline_qty_price_valid"
            ),
            models.CheckConstraint(
                condition=Q(quantity_credited__gte=0, quantity_credited__lte=F("quantity")),
                name="invline_credited_le_invoiced",
            ),
        ]


class CustomerPayment(TenantModel):
    number = models.CharField(max_length=40)
    customer = models.ForeignKey("crm.Customer", on_delete=models.PROTECT, related_name="+")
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
            models.CheckConstraint(condition=Q(amount__gt=0), name="custpay_amount_gt_0"),
            models.UniqueConstraint(fields=["organization", "number"], name="custpay_number_uniq"),
        ]

    def __str__(self) -> str:
        return self.number


class CustomerPaymentAllocation(TenantModel):
    payment = models.ForeignKey(
        CustomerPayment, on_delete=models.CASCADE, related_name="allocations"
    )
    invoice = models.ForeignKey(
        CustomerInvoice, on_delete=models.PROTECT, related_name="allocations"
    )
    amount = money_field()

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="custpayalloc_amount_gt_0"),
            models.UniqueConstraint(
                fields=["payment", "invoice"], name="custpayalloc_once_per_invoice"
            ),
        ]


class SalesReturn(TenantModel):
    number = models.CharField(max_length=40, blank=True)
    sales_order = models.ForeignKey(SalesOrder, on_delete=models.PROTECT, related_name="returns")
    delivery = models.ForeignKey(Delivery, on_delete=models.PROTECT, related_name="returns")
    warehouse = models.ForeignKey("inventory.Warehouse", on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=20, choices=DocStatus.choices, default=DocStatus.DRAFT)
    return_date = models.DateField()
    reason = models.CharField(max_length=255)
    value_total = money_field()
    journal_entry = models.ForeignKey(
        "finance.JournalEntry", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    posted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-return_date", "-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=DocStatus.values), name="return_status_valid"
            ),
            models.UniqueConstraint(
                fields=["organization", "number"],
                condition=~Q(number=""),
                name="return_number_uniq",
            ),
        ]

    def __str__(self) -> str:
        return self.number or "Draft return"


class SalesReturnLine(TenantModel):
    sales_return = models.ForeignKey(SalesReturn, on_delete=models.CASCADE, related_name="lines")
    delivery_line = models.ForeignKey(
        DeliveryLine, on_delete=models.PROTECT, related_name="return_lines"
    )
    product = models.ForeignKey("inventory.Product", on_delete=models.PROTECT, related_name="+")
    quantity = unit_field()
    unit_cost = unit_field(default=0)  # original issue cost
    value = money_field()

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(quantity__gt=0), name="rline_qty_gt_0")]


class CreditNote(TenantModel):
    number = models.CharField(max_length=40, blank=True)
    invoice = models.ForeignKey(
        CustomerInvoice, on_delete=models.PROTECT, related_name="credit_notes"
    )
    customer = models.ForeignKey("crm.Customer", on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=20, choices=DocStatus.choices, default=DocStatus.DRAFT)
    credit_date = models.DateField()
    reason = models.CharField(max_length=255)
    subtotal = money_field()
    tax_total = money_field()
    grand_total = money_field()
    journal_entry = models.ForeignKey(
        "finance.JournalEntry", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    posted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-credit_date", "-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=DocStatus.values), name="credit_status_valid"
            ),
            models.UniqueConstraint(
                fields=["organization", "number"],
                condition=~Q(number=""),
                name="credit_number_uniq",
            ),
        ]

    def __str__(self) -> str:
        return self.number or "Draft credit note"


class CreditNoteLine(TenantModel):
    credit_note = models.ForeignKey(CreditNote, on_delete=models.CASCADE, related_name="lines")
    invoice_line = models.ForeignKey(
        CustomerInvoiceLine, on_delete=models.PROTECT, related_name="credit_lines"
    )
    quantity = unit_field()
    unit_price = unit_field()
    tax_percent = unit_field(default=0)
    subtotal = money_field()
    tax_amount = money_field()
    total = money_field()

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(quantity__gt=0), name="cnline_qty_gt_0")]


# ------------------------------------------------------------------ quotations (SAL-01)
class QuoteStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    SENT = "sent", "Sent"
    ACCEPTED = "accepted", "Accepted"
    REJECTED = "rejected", "Rejected"
    EXPIRED = "expired", "Expired"


class Quotation(TenantModel):
    """A price offer to a customer. Accepting it creates a draft sales order with
    the same lines; a quotation never touches stock or the ledger."""

    number = models.CharField(max_length=40, blank=True)  # assigned when sent
    customer = models.ForeignKey("crm.Customer", on_delete=models.PROTECT, related_name="+")
    warehouse = models.ForeignKey(
        "inventory.Warehouse", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    status = models.CharField(max_length=20, choices=QuoteStatus.choices, default=QuoteStatus.DRAFT)
    quote_date = models.DateField()
    valid_until = models.DateField(null=True, blank=True)
    customer_reference = models.CharField(max_length=100, blank=True)
    notes = models.TextField(blank=True)
    subtotal = money_field()
    tax_total = money_field()
    grand_total = money_field()
    salesperson = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    sent_at = models.DateTimeField(null=True, blank=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    sales_order = models.OneToOneField(
        SalesOrder,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="source_quotation",
    )

    class Meta:
        ordering = ["-quote_date", "-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=QuoteStatus.values), name="quote_status_valid"
            ),
            models.UniqueConstraint(
                fields=["organization", "number"], condition=~Q(number=""), name="quote_number_uniq"
            ),
            models.CheckConstraint(
                condition=Q(valid_until__isnull=True) | Q(valid_until__gte=F("quote_date")),
                name="quote_valid_after_date",
            ),
        ]
        indexes = [models.Index(fields=["organization", "status", "valid_until"])]

    def __str__(self) -> str:
        return self.number or "Draft quotation"


class QuotationLine(TenantModel):
    quotation = models.ForeignKey(Quotation, on_delete=models.CASCADE, related_name="lines")
    line_no = models.PositiveSmallIntegerField()
    product = models.ForeignKey(
        "inventory.Product", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    description = models.CharField(max_length=255, blank=True)
    quantity = unit_field()
    unit_price = unit_field()
    tax_rate = models.ForeignKey(
        "finance.TaxRate", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    tax_percent = unit_field(default=0)
    subtotal = money_field()
    tax_amount = money_field()
    total = money_field()

    class Meta:
        ordering = ["line_no"]
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gt=0, unit_price__gte=0), name="quoteline_qty_price_valid"
            ),
        ]
