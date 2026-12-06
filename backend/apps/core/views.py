from django.conf import settings
from drf_spectacular.utils import extend_schema
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from .decisions import decision_records


class MetaView(APIView):
    """Public metadata the SPA reads on start-up (no secrets)."""

    permission_classes = [AllowAny]
    authentication_classes: list = []

    @extend_schema(responses={200: dict})
    def get(self, request: Request) -> Response:
        return Response({"name": "SmartBiz ERP", "api_version": "v1", "debug": settings.DEBUG})


class PendingDecisionsView(APIView):
    """Business decisions with their status (pending or approved) and what each one covers."""

    @extend_schema(responses={200: dict})
    def get(self, request: Request) -> Response:
        return Response({"results": decision_records()})
