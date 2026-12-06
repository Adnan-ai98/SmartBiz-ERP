from __future__ import annotations

from rest_framework import serializers

from apps.accounts.serializers import UserSerializer
from apps.audit.models import AuditLog

from .models import Invitation, Membership, Organization, Permission, Role


class OrganizationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Organization
        fields = [
            "id",
            "name",
            "slug",
            "legal_name",
            "tax_id",
            "base_currency",
            "locale",
            "timezone",
            "fiscal_year_start_month",
            "allow_negative_stock",
            "price_variance_tolerance_percent",
            "email",
            "phone",
            "address_line1",
            "address_line2",
            "city",
            "region",
            "postal_code",
            "country",
            "document_prefixes",
            "status",
            "created_at",
        ]
        read_only_fields = ["id", "slug", "status", "created_at"]

    def to_internal_value(self, data):  # type: ignore[no-untyped-def]
        # Accept "pkr" / "pk" and store the canonical upper-case codes.
        if hasattr(data, "copy"):
            data = data.copy()
            for key in ("base_currency", "country"):
                if isinstance(data.get(key), str):
                    data[key] = data[key].strip().upper()
        return super().to_internal_value(data)


class RoleBriefSerializer(serializers.ModelSerializer):
    class Meta:
        model = Role
        fields = ["id", "name", "is_system"]


class MyMembershipSerializer(serializers.ModelSerializer):
    """One row of the org switcher."""

    organization = OrganizationSerializer()
    roles = RoleBriefSerializer(many=True)

    class Meta:
        model = Membership
        fields = ["id", "organization", "is_owner", "status", "roles", "joined_at"]


class MemberSerializer(serializers.ModelSerializer):
    user = UserSerializer()
    roles = RoleBriefSerializer(many=True)

    class Meta:
        model = Membership
        fields = ["id", "user", "status", "is_owner", "roles", "joined_at", "created_at"]


class MemberRolesSerializer(serializers.Serializer):
    role_ids = serializers.ListField(child=serializers.UUIDField(), allow_empty=True)


class PermissionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Permission
        fields = ["code", "module", "description"]


class RoleSerializer(serializers.ModelSerializer):
    permissions = serializers.SerializerMethodField()
    member_count = serializers.SerializerMethodField()

    class Meta:
        model = Role
        fields = [
            "id",
            "name",
            "description",
            "is_system",
            "permissions",
            "member_count",
            "created_at",
            "updated_at",
        ]

    def get_permissions(self, obj: Role) -> list[str]:
        return sorted(p.code for p in obj.permissions.all())

    def get_member_count(self, obj: Role) -> int:
        if hasattr(obj, "member_count"):
            return int(obj.member_count)
        return Membership.objects.filter(roles=obj).count()


class RoleWriteSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=100)
    description = serializers.CharField(max_length=255, allow_blank=True, required=False)
    permission_codes = serializers.ListField(child=serializers.CharField(), allow_empty=True)


class InvitationSerializer(serializers.ModelSerializer):
    roles = RoleBriefSerializer(many=True, read_only=True)
    invited_by = serializers.EmailField(source="invited_by.email", read_only=True, default=None)
    status = serializers.CharField(read_only=True)

    class Meta:
        model = Invitation
        fields = [
            "id",
            "email",
            "roles",
            "status",
            "invited_by",
            "expires_at",
            "accepted_at",
            "revoked_at",
            "created_at",
        ]


class InvitationCreateSerializer(serializers.Serializer):
    email = serializers.EmailField()
    role_ids = serializers.ListField(child=serializers.UUIDField(), allow_empty=True)


class InvitationPreviewSerializer(serializers.Serializer):
    email = serializers.EmailField()
    organization_name = serializers.CharField()
    invited_by = serializers.CharField(allow_null=True)
    account_exists = serializers.BooleanField()
    expires_at = serializers.DateTimeField()


class InvitationAcceptSerializer(serializers.Serializer):
    token = serializers.CharField()
    full_name = serializers.CharField(required=False, allow_blank=True, default="")
    password = serializers.CharField(
        required=False, allow_blank=True, default="", trim_whitespace=False
    )


class RegisterSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(trim_whitespace=False)
    full_name = serializers.CharField(max_length=255)
    organization_name = serializers.CharField(max_length=255)
    base_currency = serializers.CharField(max_length=3)
    locale = serializers.CharField(max_length=35)
    timezone = serializers.CharField(max_length=64)
    fiscal_year_start_month = serializers.IntegerField(min_value=1, max_value=12)


class AuditLogSerializer(serializers.ModelSerializer):
    actor_email = serializers.EmailField(source="actor_user.email", read_only=True, default=None)

    class Meta:
        model = AuditLog
        fields = [
            "id",
            "created_at",
            "actor_type",
            "actor_email",
            "action",
            "entity_type",
            "entity_id",
            "entity_label",
            "changes",
            "request_id",
            "ip_address",
        ]
