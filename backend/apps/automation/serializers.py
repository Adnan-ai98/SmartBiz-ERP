from __future__ import annotations

from typing import Any

from rest_framework import serializers

from .models import ApiKey, InboundEvent, OutboxEvent, WebhookDelivery, WebhookSubscription


class WebhookSubscriptionSerializer(serializers.ModelSerializer):
    event_types = serializers.ListField(child=serializers.CharField(max_length=100))
    secret_rotated_at = serializers.DateTimeField(read_only=True)
    stats = serializers.SerializerMethodField()

    class Meta:
        model = WebhookSubscription
        fields = [
            "id",
            "name",
            "target_url",
            "event_types",
            "is_active",
            "disabled_reason",
            "secret_rotated_at",
            "stats",
            "created_at",
        ]
        read_only_fields = ["disabled_reason"]

    def get_stats(self, obj: WebhookSubscription) -> dict[str, int]:
        out = {"succeeded": 0, "retrying": 0, "dead": 0, "pending": 0}
        if hasattr(obj, "n_succeeded"):  # annotated by the list/detail queryset
            return {k: int(getattr(obj, f"n_{k}")) for k in out}
        for status in obj.deliveries.values_list("status", flat=True):
            out[status] = out.get(status, 0) + 1
        return out


class SecretResponseSerializer(serializers.Serializer):
    secret = serializers.CharField()


class OutboxEventSerializer(serializers.ModelSerializer):
    delivery_count = serializers.SerializerMethodField()

    class Meta:
        model = OutboxEvent
        fields = [
            "id",
            "event_type",
            "event_version",
            "status",
            "occurred_at",
            "dispatched_at",
            "payload",
            "delivery_count",
        ]

    def get_delivery_count(self, obj: OutboxEvent) -> int:
        if hasattr(obj, "n_deliveries"):
            return int(obj.n_deliveries)
        return obj.deliveries.count()


class WebhookDeliverySerializer(serializers.ModelSerializer):
    event = serializers.SerializerMethodField()
    subscription = serializers.SerializerMethodField()

    class Meta:
        model = WebhookDelivery
        fields = [
            "id",
            "event",
            "subscription",
            "status",
            "attempt_count",
            "next_attempt_at",
            "last_attempt_at",
            "last_status_code",
            "last_error",
            "last_duration_ms",
            "succeeded_at",
            "created_at",
        ]

    def get_event(self, obj: WebhookDelivery) -> dict[str, Any]:
        return {
            "id": str(obj.event_id),
            "event_type": obj.event.event_type,
            "occurred_at": obj.event.occurred_at,
        }

    def get_subscription(self, obj: WebhookDelivery) -> dict[str, Any]:
        return {"id": str(obj.subscription_id), "name": obj.subscription.name}


class ApiKeySerializer(serializers.ModelSerializer):
    status = serializers.SerializerMethodField()

    class Meta:
        model = ApiKey
        fields = [
            "id",
            "name",
            "prefix",
            "permission_codes",
            "allowed_ips",
            "status",
            "last_used_at",
            "expires_at",
            "revoked_at",
            "created_at",
        ]

    def get_status(self, obj: ApiKey) -> str:
        from django.utils import timezone

        if obj.revoked_at:
            return "revoked"
        if obj.expires_at and obj.expires_at <= timezone.now():
            return "expired"
        return "active"


class ApiKeyInput(serializers.Serializer):
    name = serializers.CharField(max_length=150)
    permission_codes = serializers.ListField(child=serializers.CharField(max_length=100))
    expires_at = serializers.DateTimeField(required=False, allow_null=True)
    allowed_ips = serializers.ListField(
        child=serializers.IPAddressField(), required=False, default=list
    )


class ApiKeyCreatedSerializer(ApiKeySerializer):
    key = serializers.CharField(read_only=True)
    signing_secret = serializers.CharField(read_only=True)

    class Meta(ApiKeySerializer.Meta):
        fields = [*ApiKeySerializer.Meta.fields, "key", "signing_secret"]


class InboundEventSerializer(serializers.ModelSerializer):
    api_key = serializers.SerializerMethodField()

    class Meta:
        model = InboundEvent
        fields = [
            "id",
            "api_key",
            "source",
            "idempotency_key",
            "action",
            "payload",
            "status",
            "error",
            "response_status",
            "received_at",
            "processed_at",
        ]

    def get_api_key(self, obj: InboundEvent) -> dict[str, Any] | None:
        k = obj.api_key
        return {"id": str(k.pk), "name": k.name, "prefix": k.prefix} if k else None
