"""
Double-entry ledger.

Plain-language rules (DATABASE_SCHEMA §8):
- Every journal entry has at least two lines and total debits == total credits.
- Each line is either a debit or a credit, never both, never negative.
- Posted entries and their lines can never change. Mistakes are corrected by
  posting a *reversing* entry (same lines with debit/credit swapped).
- Amounts are Decimal with 2 places. No floats anywhere.

The database enforces the important parts itself (CHECK constraints, a trigger
that blocks edits to posted entries, and a deferred trigger that refuses to
commit an unbalanced posted entry), so even a bug in Python can't break them.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models

from apps.core.money import MONEY_DECIMALS, MONEY_MAX_DIGITS, RATE_DECIMALS, RATE_MAX_DIGITS
from apps.organizations.tenancy import TenantModel


def _money(**kw: object) -> models.DecimalField:
    return models.DecimalField(max_digits=MONEY_MAX_DIGITS, decimal_places=MONEY_DECIMALS, **kw)  # type: ignore[arg-type]


class AccountType(models.TextChoices):
    ASSET = "asset", "Asset"
    LIABILITY = "liability", "Liability"
    EQUITY = "equity", "Equity"
    INCOME = "income", "Income"
    EXPENSE = "expense", "Expense"


# Normal balance side: assets and expenses grow with debits; the rest with credits.
DEBIT_NORMAL = {AccountType.ASSET, AccountType.EXPENSE}


class Account(TenantModel):
    code = models.CharField(max_length=20)
    name = models.CharField(max_length=255)
    account_type = models.CharField(max_length=20, choices=AccountType.choices)
    subtype = models.CharField(max_length=30, blank=True)
    parent = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="children"
    )
    is_postable = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)
    description = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "code"], name="account_org_code_uniq"),
            # Target of composite FKs from journal lines (cross-tenant safety at DB level).
            models.UniqueConstraint(fields=["organization", "id"], name="account_org_id_uniq"),
            models.CheckConstraint(
                condition=models.Q(account_type__in=AccountType.values), name="account_type_valid"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.code} {self.name}"

    @property
    def is_debit_normal(self) -> bool:
        return self.account_type in DEBIT_NORMAL


class FiscalYear(TenantModel):
    name = models.CharField(max_length=50)
    start_date = models.DateField()
    end_date = models.DateField()
    is_closed = models.BooleanField(default=False)

    class Meta:
        ordering = ["start_date"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "start_date"], name="fy_org_start_uniq"
            ),
            models.CheckConstraint(
                condition=models.Q(end_date__gt=models.F("start_date")), name="fy_dates_valid"
            ),
        ]

    def __str__(self) -> str:
        return self.name


class PeriodStatus(models.TextChoices):
    OPEN = "open", "Open"
    CLOSED = "closed", "Closed"


class AccountingPeriod(TenantModel):
    fiscal_year = models.ForeignKey(FiscalYear, on_delete=models.CASCADE, related_name="periods")
    name = models.CharField(max_length=50)
    start_date = models.DateField()
    end_date = models.DateField()
    status = models.CharField(
        max_length=10, choices=PeriodStatus.choices, default=PeriodStatus.OPEN
    )

    class Meta:
        ordering = ["start_date"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "start_date"], name="period_org_start_uniq"
            ),
            models.CheckConstraint(
                condition=models.Q(end_date__gte=models.F("start_date")), name="period_dates_valid"
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=PeriodStatus.values), name="period_status_valid"
            ),
        ]
        indexes = [models.Index(fields=["organization", "start_date", "end_date"])]

    def __str__(self) -> str:
        return self.name


class Journal(TenantModel):
    code = models.CharField(max_length=10)
    name = models.CharField(max_length=100)

    class Meta:
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "code"], name="journal_org_code_uniq")
        ]

    def __str__(self) -> str:
        return f"{self.code} {self.name}"


class EntryStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    POSTED = "posted", "Posted"


class JournalEntry(TenantModel):
    journal = models.ForeignKey(Journal, on_delete=models.PROTECT, related_name="entries")
    number = models.CharField(max_length=40, blank=True)
    entry_date = models.DateField()
    period = models.ForeignKey(
        AccountingPeriod, null=True, blank=True, on_delete=models.PROTECT, related_name="entries"
    )
    status = models.CharField(max_length=10, choices=EntryStatus.choices, default=EntryStatus.DRAFT)
    memo = models.CharField(max_length=255, blank=True)
    source_type = models.CharField(max_length=50, blank=True)
    source_id = models.UUIDField(null=True, blank=True)
    reverses_entry = models.OneToOneField(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="reversal_of_set"
    )
    reversed_by_entry = models.OneToOneField(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="reversed_set"
    )
    posted_at = models.DateTimeField(null=True, blank=True)
    posted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        ordering = ["-entry_date", "-created_at"]
        verbose_name_plural = "journal entries"
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "journal", "number"],
                condition=~models.Q(number=""),
                name="je_org_journal_number_uniq",
            ),
            # One active (non-reversal) entry per source document: retries and
            # double clicks can never post the same delivery/receipt/invoice twice.
            models.UniqueConstraint(
                fields=["organization", "source_type", "source_id"],
                condition=models.Q(source_id__isnull=False, reverses_entry__isnull=True),
                name="je_one_entry_per_source",
            ),
            models.UniqueConstraint(fields=["organization", "id"], name="je_org_id_uniq"),
            models.CheckConstraint(
                condition=models.Q(status__in=EntryStatus.values), name="je_status_valid"
            ),
            models.CheckConstraint(
                condition=models.Q(status="draft")
                | models.Q(period__isnull=False, posted_at__isnull=False),
                name="je_posted_has_period",
            ),
        ]
        indexes = [
            models.Index(fields=["organization", "entry_date"], name="je_org_date_idx"),
            models.Index(
                fields=["organization", "source_type", "source_id"], name="je_org_source_idx"
            ),
        ]

    def __str__(self) -> str:
        return self.number or f"Draft {self.pk}"

    @property
    def is_posted(self) -> bool:
        return self.status == EntryStatus.POSTED


class JournalLine(TenantModel):
    entry = models.ForeignKey(JournalEntry, on_delete=models.CASCADE, related_name="lines")
    line_no = models.PositiveSmallIntegerField(default=1)
    account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="lines")
    debit = _money(default=0)
    credit = _money(default=0)
    description = models.CharField(max_length=255, blank=True)
    partner_type = models.CharField(max_length=20, blank=True)
    partner_id = models.UUIDField(null=True, blank=True)

    class Meta:
        ordering = ["line_no"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(debit__gte=0, credit__gte=0), name="jl_non_negative"
            ),
            models.CheckConstraint(
                condition=(models.Q(debit__gt=0, credit=0) | models.Q(credit__gt=0, debit=0)),
                name="jl_one_side_only",
            ),
        ]
        indexes = [models.Index(fields=["organization", "account"], name="jl_org_account_idx")]


class TaxRate(TenantModel):
    """Fully organization-defined (e.g. 'Sales Tax 18%', 'VAT 20%', 'GST 10%')."""

    name = models.CharField(max_length=100)
    rate = models.DecimalField(max_digits=RATE_MAX_DIGITS, decimal_places=RATE_DECIMALS)
    sales_tax_account = models.ForeignKey(
        Account, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    purchase_tax_account = models.ForeignKey(
        Account, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["rate", "name"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "name"], name="taxrate_org_name_uniq"),
            models.CheckConstraint(
                condition=models.Q(rate__gte=0, rate__lte=100), name="taxrate_0_100"
            ),
        ]

    def __str__(self) -> str:
        return self.name


class PaymentCategory(models.TextChoices):
    CASH = "cash", "Cash"
    BANK_TRANSFER = "bank_transfer", "Bank transfer"
    CARD = "card", "Card"
    CHEQUE = "cheque", "Cheque"
    MOBILE_WALLET = "mobile_wallet", "Mobile wallet"
    OTHER = "other", "Other"


class PaymentMethod(TenantModel):
    name = models.CharField(max_length=100)
    category = models.CharField(max_length=20, choices=PaymentCategory.choices)
    default_account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+")
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "name"], name="paymethod_org_name_uniq"
            ),
            models.CheckConstraint(
                condition=models.Q(category__in=PaymentCategory.values),
                name="paymethod_category_valid",
            ),
        ]

    def __str__(self) -> str:
        return self.name


# Roles a posting can ask for. Services never hard-code account codes; they ask
# PostingConfig for "the inventory account" and the organization decides which.
POSTING_ROLES = (
    "cash",
    "bank",
    "receivable",
    "payable",
    "inventory",
    "input_tax",
    "output_tax",
    "grni",
    "salaries_payable",
    "deductions_payable",
    "owner_equity",
    "opening_balance_equity",
    "retained_earnings",
    "sales_revenue",
    "service_revenue",
    "cogs",
    "price_variance",
    "salaries_expense",
    "inventory_adjustment",
)


class PostingConfig(models.Model):
    organization = models.OneToOneField(
        "organizations.Organization",
        on_delete=models.CASCADE,
        primary_key=True,
        related_name="posting_config",
    )
    accounts = models.JSONField(default=dict)  # role -> account id (str)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"Posting config for {self.organization_id}"
