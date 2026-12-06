"""AI assistant API (API_DESIGN §7.9)."""

from __future__ import annotations

from typing import Any

from django.db.models import QuerySet, Sum
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, status
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle

from apps.finance.services import _today
from apps.organizations.context import (
    TenantAPIView,
    TenantScopedViewSet,
    current_user,
    tenant_org,
    tenant_permissions,
)

from . import orchestrator
from . import permissions as P
from .models import Conversation, UsageDaily
from .serializers import (
    AiMessageSerializer,
    AskInput,
    ConversationDetailSerializer,
    ConversationSerializer,
    UsageRowSerializer,
)
from .tools import ToolContext, tools_for


class AssistantThrottle(UserRateThrottle):
    scope = "ai_assistant"  # 20/min per user (settings)


class ConversationViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.DestroyModelMixin,
    TenantScopedViewSet,
):
    """Users only ever see their own conversations."""

    queryset = Conversation.objects.all()
    required_permissions = {
        key: [P.USE_ASSISTANT] for key in ("list", "retrieve", "create", "destroy", "messages")
    }

    def get_serializer_class(self) -> Any:
        return ConversationDetailSerializer if self.action == "retrieve" else ConversationSerializer

    def get_queryset(self) -> QuerySet[Conversation]:
        return super().get_queryset().filter(user=current_user(self.request))

    def get_throttles(self) -> list[Any]:
        if self.action == "messages":
            return [AssistantThrottle()]
        return super().get_throttles()

    def perform_create(self, serializer: Any) -> None:
        serializer.save(
            organization=tenant_org(self.request), user=current_user(self.request), provider=""
        )

    @extend_schema(request=AskInput, responses={201: AiMessageSerializer})
    @action(detail=True, methods=["post"])
    def messages(self, request: Request, pk: Any = None) -> Response:
        """Ask a question; the reply includes tool_calls and sources."""
        conversation = self.get_object()
        s = AskInput(data=request.data)
        s.is_valid(raise_exception=True)
        org = tenant_org(request)
        ctx = ToolContext(org, current_user(request), tenant_permissions(request), _today(org))
        msg = orchestrator.ask(
            ctx=ctx, conversation=conversation, content=s.validated_data["content"]
        )
        return Response(AiMessageSerializer(msg).data, status=status.HTTP_201_CREATED)


class ToolsView(TenantAPIView):
    required_permissions = {"get": [P.USE_ASSISTANT]}

    @extend_schema(responses={200: dict})
    def get(self, request: Request) -> Response:
        return Response(
            [
                {"name": t.name, "description": t.description, "permissions": list(t.permissions)}
                for t in tools_for(tenant_permissions(request))
            ]
        )


class UsageView(TenantAPIView):
    required_permissions = {"get": [P.VIEW_USAGE]}

    @extend_schema(responses={200: dict})
    def get(self, request: Request) -> Response:
        from django.conf import settings

        org = tenant_org(request)
        today = _today(org)
        qs = UsageDaily.objects.filter(organization=org).select_related("user")
        totals = qs.filter(day=today).aggregate(
            requests=Sum("requests"),
            input_tokens=Sum("input_tokens"),
            output_tokens=Sum("output_tokens"),
        )
        return Response(
            {
                "today": today,
                "daily_token_quota": int(getattr(settings, "AI_DAILY_TOKEN_QUOTA", 0)),
                "today_totals": {k: v or 0 for k, v in totals.items()},
                "rows": UsageRowSerializer(qs[:60], many=True).data,
            }
        )
