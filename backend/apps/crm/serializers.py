from __future__ import annotations

from typing import Any

from django.contrib.auth import get_user_model
from rest_framework import serializers

from apps.organizations.models import Membership
from apps.organizations.tenancy import TenantPrimaryKeyRelatedField

from .models import Activity, Contact, Customer, Lead, Opportunity


class MemberUserField(serializers.PrimaryKeyRelatedField):
    """A user who is an active member of the current organization."""

    def get_queryset(self) -> Any:
        org = self.context.get("organization")
        if org is None:
            return get_user_model().objects.none()
        ids = Membership.objects.filter(organization=org, status="active").values("user_id")
        return get_user_model().objects.filter(pk__in=ids)


def _user_ref(u: Any) -> dict[str, str] | None:
    return {"id": str(u.pk), "full_name": u.full_name, "email": u.email} if u else None


class _OwnedSerializer(serializers.ModelSerializer):
    owner = MemberUserField(allow_null=True, required=False)
    owner_detail = serializers.SerializerMethodField()

    def get_owner_detail(self, obj: Any) -> dict[str, str] | None:
        return _user_ref(obj.owner)


class ContactSerializer(serializers.ModelSerializer):
    customer = TenantPrimaryKeyRelatedField(queryset=Customer.objects.all(), required=False)

    class Meta:
        model = Contact
        fields = [
            "id",
            "customer",
            "first_name",
            "last_name",
            "email",
            "phone",
            "job_title",
            "is_primary",
        ]


class CustomerSerializer(_OwnedSerializer):
    code = serializers.CharField(max_length=30, required=False, allow_blank=True)

    class Meta:
        model = Customer
        fields = [
            "id",
            "code",
            "customer_type",
            "name",
            "email",
            "phone",
            "tax_id",
            "billing_address",
            "shipping_address",
            "payment_terms_days",
            "credit_limit",
            "owner",
            "owner_detail",
            "notes",
            "is_active",
            "created_at",
        ]
        read_only_fields = ["is_active"]


class LeadSerializer(_OwnedSerializer):
    converted_customer = serializers.SerializerMethodField()

    class Meta:
        model = Lead
        fields = [
            "id",
            "title",
            "company_name",
            "contact_name",
            "email",
            "phone",
            "source",
            "status",
            "estimated_value",
            "notes",
            "lost_reason",
            "owner",
            "owner_detail",
            "converted_customer",
            "converted_at",
            "created_at",
        ]
        read_only_fields = ["converted_at"]

    def get_converted_customer(self, obj: Lead) -> dict[str, str] | None:
        c = obj.converted_customer
        return {"id": str(c.pk), "code": c.code, "name": c.name} if c else None


class OpportunitySerializer(_OwnedSerializer):
    customer = TenantPrimaryKeyRelatedField(queryset=Customer.objects.all())
    customer_name = serializers.CharField(source="customer.name", read_only=True)
    lead = TenantPrimaryKeyRelatedField(
        queryset=Lead.objects.all(), allow_null=True, required=False
    )

    class Meta:
        model = Opportunity
        fields = [
            "id",
            "name",
            "customer",
            "customer_name",
            "lead",
            "stage",
            "expected_value",
            "probability",
            "expected_close_date",
            "owner",
            "owner_detail",
            "closed_at",
            "lost_reason",
            "notes",
            "created_at",
        ]
        read_only_fields = ["closed_at", "lost_reason"]

    def validate_probability(self, value: int) -> int:
        if not 0 <= value <= 100:
            raise serializers.ValidationError("Must be between 0 and 100.")
        return value


class ActivitySerializer(_OwnedSerializer):
    class Meta:
        model = Activity
        fields = [
            "id",
            "activity_type",
            "subject",
            "body",
            "due_at",
            "is_done",
            "related_type",
            "related_id",
            "owner",
            "owner_detail",
            "created_at",
        ]


class ConvertLeadInput(serializers.Serializer):
    create_opportunity = serializers.BooleanField(default=True)
    opportunity_name = serializers.CharField(
        max_length=255, required=False, allow_blank=True, default=""
    )


class LostInput(serializers.Serializer):
    reason = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")
