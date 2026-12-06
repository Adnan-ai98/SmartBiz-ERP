"""Automation admin API (API_DESIGN §7.10): webhooks, logs, API keys."""

from __future__ import annotations

from typing import Any

from django.db.models import Count, Q, QuerySet
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, status
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from apps.organizations.context import (
    TenantAPIView,
    TenantScopedViewSet,
    current_user,
    tenant_org,
    tenant_permissions,
)

from . import permissions as P
from . import services
from .catalogue import EVENT_TYPES
from .models import ApiKey, InboundEvent, OutboxEvent, WebhookDelivery, WebhookSubscription
from .serializers import (
    ApiKeyCreatedSerializer,
    ApiKeyInput,
    ApiKeySerializer,
    InboundEventSerializer,
    OutboxEventSerializer,
    SecretResponseSerializer,
    WebhookDeliverySerializer,
    WebhookSubscriptionSerializer,
)


def _ctx(view: Any) -> dict[str, Any]:
    return {"organization": tenant_org(view.request), "actor": current_user(view.request)}


class WebhookSubscriptionViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    mixins.DestroyModelMixin,
    TenantScopedViewSet,
):
    serializer_class = WebhookSubscriptionSerializer
    # Delivery counts per status in the same query (no N+1 on the list).
    queryset = WebhookSubscription.objects.annotate(
        **{
            f"n_{s}": Count("deliveries", filter=Q(deliveries__status=s))
            for s in ("succeeded", "retrying", "dead", "pending")
        }
    ).order_by("name")
    pagination_class = None
    required_permissions = {
        key: [P.MANAGE_WEBHOOKS]
        for key in (
            "list",
            "retrieve",
            "create",
            "update",
            "partial_update",
            "destroy",
            "test",
            "rotate_secret",
        )
    }

    @extend_schema(responses={201: WebhookSubscriptionSerializer})
    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        s = self.get_serializer(data=request.data)
        s.is_valid(raise_exception=True)
        sub, secret = services.save_subscription(**_ctx(self), data=s.validated_data)
        return Response(
            {**WebhookSubscriptionSerializer(sub).data, "secret": secret},
            status=status.HTTP_201_CREATED,
        )

    def perform_update(self, serializer: Any) -> None:
        serializer.instance, _ = services.save_subscription(
            **_ctx(self), data=serializer.validated_data, subscription=serializer.instance
        )

    def perform_destroy(self, instance: WebhookSubscription) -> None:
        services.delete_subscription(**_ctx(self), subscription=instance)

    @extend_schema(request=None, responses={200: WebhookDeliverySerializer})
    @action(detail=True, methods=["post"])
    def test(self, request: Request, pk: Any = None) -> Response:
        """Send an ``automation.test`` event to this endpoint now and show the result."""
        d = services.send_test(**_ctx(self), subscription=self.get_object())
        return Response(WebhookDeliverySerializer(d).data)

    @extend_schema(request=None, responses={200: SecretResponseSerializer})
    @action(detail=True, methods=["post"], url_path="rotate-secret")
    def rotate_secret(self, request: Request, pk: Any = None) -> Response:
        """New signing secret (shown once). The old one stays valid for 24 hours."""
        secret = services.rotate_secret(**_ctx(self), subscription=self.get_object())
        return Response({"secret": secret})


class OutboxEventViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, TenantScopedViewSet):
    serializer_class = OutboxEventSerializer
    queryset = OutboxEvent.objects.annotate(n_deliveries=Count("deliveries")).order_by(
        "-occurred_at"
    )
    required_permissions = {"list": [P.VIEW_LOGS], "retrieve": [P.VIEW_LOGS]}

    def get_queryset(self) -> QuerySet[OutboxEvent]:
        qs = super().get_queryset()
        p = self.request.query_params
        if p.get("event_type"):
            qs = qs.filter(event_type=p["event_type"])
        if p.get("status"):
            qs = qs.filter(status=p["status"])
        return qs

    @extend_schema(parameters=[OpenApiParameter(n, str) for n in ("event_type", "status")])
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)


class WebhookDeliveryViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, TenantScopedViewSet):
    serializer_class = WebhookDeliverySerializer
    queryset = WebhookDelivery.objects.select_related("event", "subscription")
    required_permissions = {
        "list": [P.VIEW_LOGS],
        "retrieve": [P.VIEW_LOGS],
        "retry": [P.VIEW_LOGS, P.MANAGE_WEBHOOKS],
    }

    def get_queryset(self) -> QuerySet[WebhookDelivery]:
        qs = super().get_queryset()
        p = self.request.query_params
        if p.get("status"):
            qs = qs.filter(status__in=p["status"].split(","))
        if p.get("subscription"):
            qs = qs.filter(subscription_id=p["subscription"])
        return qs

    @extend_schema(parameters=[OpenApiParameter(n, str) for n in ("status", "subscription")])
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    @extend_schema(request=None, responses={200: WebhookDeliverySerializer})
    @action(detail=True, methods=["post"])
    def retry(self, request: Request, pk: Any = None) -> Response:
        self.get_object()
        services.retry_delivery(**_ctx(self), delivery_id=pk)
        d = services.deliver(pk, force=True)
        return Response(WebhookDeliverySerializer(d or WebhookDelivery.objects.get(pk=pk)).data)


class ApiKeyViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, TenantScopedViewSet):
    serializer_class = ApiKeySerializer
    queryset = ApiKey.objects.all()
    pagination_class = None
    required_permissions = {
        key: [P.MANAGE_API_KEYS] for key in ("list", "retrieve", "create", "revoke")
    }

    @extend_schema(request=ApiKeyInput, responses={201: ApiKeyCreatedSerializer})
    def create(self, request: Request) -> Response:
        s = ApiKeyInput(data=request.data)
        s.is_valid(raise_exception=True)
        key, full_key, signing_secret = services.create_api_key(
            **_ctx(self), granted=tenant_permissions(request), **s.validated_data
        )
        return Response(
            {**ApiKeySerializer(key).data, "key": full_key, "signing_secret": signing_secret},
            status=status.HTTP_201_CREATED,
        )

    @extend_schema(request=None, responses={200: ApiKeySerializer})
    @action(detail=True, methods=["post"])
    def revoke(self, request: Request, pk: Any = None) -> Response:
        key = services.revoke_api_key(**_ctx(self), key=self.get_object())
        return Response(ApiKeySerializer(key).data)


class InboundEventViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, TenantScopedViewSet):
    serializer_class = InboundEventSerializer
    queryset = InboundEvent.objects.select_related("api_key")
    required_permissions = {"list": [P.VIEW_LOGS], "retrieve": [P.VIEW_LOGS]}


class EventTypesView(TenantAPIView):
    required_permissions = {"get": [P.MANAGE_WEBHOOKS]}

    @extend_schema(responses={200: dict})
    def get(self, request: Request) -> Response:
        return Response([{"event_type": k, "description": v} for k, v in EVENT_TYPES.items()])
