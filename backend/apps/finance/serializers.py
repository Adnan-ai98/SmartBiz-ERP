from __future__ import annotations

from decimal import Decimal

from rest_framework import serializers

from apps.organizations.tenancy import TenantPrimaryKeyRelatedField

from .models import (
    POSTING_ROLES,
    Account,
    AccountingPeriod,
    FiscalYear,
    JournalEntry,
    JournalLine,
    PaymentMethod,
    TaxRate,
)


class AccountSerializer(serializers.ModelSerializer):
    parent = TenantPrimaryKeyRelatedField(  # type: ignore[assignment]
        queryset=Account.objects.all(), allow_null=True, required=False
    )
    balance = serializers.DecimalField(
        max_digits=18, decimal_places=2, read_only=True, default=None
    )

    class Meta:
        model = Account
        fields = [
            "id",
            "code",
            "name",
            "account_type",
            "subtype",
            "parent",
            "is_postable",
            "is_active",
            "description",
            "balance",
        ]


class AccountBriefSerializer(serializers.ModelSerializer):
    class Meta:
        model = Account
        fields = ["id", "code", "name", "account_type"]


class PeriodSerializer(serializers.ModelSerializer):
    class Meta:
        model = AccountingPeriod
        fields = ["id", "name", "start_date", "end_date", "status"]


class FiscalYearSerializer(serializers.ModelSerializer):
    periods = PeriodSerializer(many=True, read_only=True)

    class Meta:
        model = FiscalYear
        fields = ["id", "name", "start_date", "end_date", "is_closed", "periods"]


class JournalLineSerializer(serializers.ModelSerializer):
    account = AccountBriefSerializer()

    class Meta:
        model = JournalLine
        fields = [
            "id",
            "line_no",
            "account",
            "debit",
            "credit",
            "description",
            "partner_type",
            "partner_id",
        ]


class JournalEntrySerializer(serializers.ModelSerializer):
    journal = serializers.CharField(source="journal.code")
    lines = JournalLineSerializer(many=True)
    period = serializers.CharField(source="period.name", default=None)
    posted_by = serializers.EmailField(source="posted_by.email", default=None)
    reverses_entry = serializers.SerializerMethodField()
    reversed_by_entry = serializers.SerializerMethodField()
    total = serializers.SerializerMethodField()

    class Meta:
        model = JournalEntry
        fields = [
            "id",
            "journal",
            "number",
            "entry_date",
            "period",
            "status",
            "memo",
            "source_type",
            "source_id",
            "reverses_entry",
            "reversed_by_entry",
            "posted_at",
            "posted_by",
            "total",
            "lines",
            "created_at",
        ]

    def _ref(self, e: JournalEntry | None) -> dict[str, str] | None:
        return {"id": str(e.pk), "number": e.number} if e else None

    def get_reverses_entry(self, obj: JournalEntry) -> dict[str, str] | None:
        return self._ref(obj.reverses_entry)

    def get_reversed_by_entry(self, obj: JournalEntry) -> dict[str, str] | None:
        return self._ref(obj.reversed_by_entry)

    def get_total(self, obj: JournalEntry) -> str:
        return str(sum((ln.debit for ln in obj.lines.all()), 0) or "0.00")


class DraftLineInput(serializers.Serializer):
    account = serializers.UUIDField()
    debit = serializers.DecimalField(
        max_digits=18, decimal_places=2, required=False, default=Decimal("0")
    )
    credit = serializers.DecimalField(
        max_digits=18, decimal_places=2, required=False, default=Decimal("0")
    )
    description = serializers.CharField(
        max_length=255, required=False, allow_blank=True, default=""
    )


class DraftEntryInput(serializers.Serializer):
    journal = serializers.CharField(max_length=10, default="GEN")
    entry_date = serializers.DateField()
    memo = serializers.CharField(max_length=255, allow_blank=True, default="")
    lines = DraftLineInput(many=True)


class ReverseInput(serializers.Serializer):
    reversal_date = serializers.DateField(required=False)
    memo = serializers.CharField(max_length=255, allow_blank=True, default="")


class TaxRateSerializer(serializers.ModelSerializer):
    sales_tax_account = TenantPrimaryKeyRelatedField(
        queryset=Account.objects.all(), allow_null=True, required=False
    )
    purchase_tax_account = TenantPrimaryKeyRelatedField(
        queryset=Account.objects.all(), allow_null=True, required=False
    )

    class Meta:
        model = TaxRate
        fields = ["id", "name", "rate", "sales_tax_account", "purchase_tax_account", "is_active"]

    def validate_rate(self, value):  # type: ignore[no-untyped-def]
        if value < 0 or value > 100:
            raise serializers.ValidationError("Rate must be between 0 and 100.")
        return value


class PaymentMethodSerializer(serializers.ModelSerializer):
    default_account = TenantPrimaryKeyRelatedField(queryset=Account.objects.all())

    class Meta:
        model = PaymentMethod
        fields = ["id", "name", "category", "default_account", "is_active"]


class PostingConfigSerializer(serializers.Serializer):
    accounts = serializers.DictField(child=serializers.UUIDField())

    def validate_accounts(self, value):  # type: ignore[no-untyped-def]
        bad = [k for k in value if k not in POSTING_ROLES]
        if bad:
            raise serializers.ValidationError(f"Unknown roles: {', '.join(bad)}")
        return value
