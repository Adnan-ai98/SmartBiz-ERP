"""
``/integrations/n8n/*``: what n8n workflows call (API_DESIGN §7.10).

Authentication is an API key (no user, no X-Organization-ID: the key decides
the organization). POST actions are HMAC-signed and idempotent; see
``apps.automation.inbound``.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers, status
from rest_framework.request import Request
from rest_framework.response import Response

from apps.audit.services import _jsonable, record
from apps.automation import permissions as AP
from apps.automation.inbound import IntegrationAPIView
from apps.automation.models import OutboxEvent
from apps.core.exceptions import NotFound, ValidationFailed
from apps.core.params import date_param
from apps.finance.services import _today
from apps.hr import permissions as HP
from apps.hr.models import Employee
from apps.inventory import permissions as IP
from apps.inventory import selectors as stock
from apps.inventory.models import Product
from apps.procurement import permissions as PP
from apps.procurement import services as buying
from apps.sales import permissions as SP
from apps.sales import selectors as selling

from . import permissions as P
from .selectors import daily_summary


class DailySummaryView(IntegrationAPIView):
    required_permissions = {"get": [P.VIEW_DAILY_SUMMARY]}

    @extend_schema(parameters=[OpenApiParameter("date", str)], responses={200: dict})
    def get(self, request: Request) -> Response:
        org = self.organization
        day = date_param(request, "date") or (_today(org) - dt.timedelta(days=1))
        return Response(_jsonable(daily_summary(org, day)))


class OverdueInvoicesView(IntegrationAPIView):
    required_permissions = {"get": [SP.VIEW_INVOICE]}

    @extend_schema(responses={200: dict})
    def get(self, request: Request) -> Response:
        org = self.organization
        rows = selling.overdue_invoices(org, _today(org))
        return Response(
            _jsonable({"currency": org.base_currency, "locale": org.locale, "invoices": rows})
        )


class LowStockView(IntegrationAPIView):
    required_permissions = {"get": [IP.VIEW_STOCK]}

    @extend_schema(responses={200: dict})
    def get(self, request: Request) -> Response:
        return Response(_jsonable({"items": stock.low_stock_items(self.organization, limit=200)}))


class EmployeeOnboardingView(IntegrationAPIView):
    required_permissions = {"get": [HP.VIEW_EMPLOYEE]}

    @extend_schema(responses={200: dict})
    def get(self, request: Request, pk: Any) -> Response:
        emp = (
            Employee.objects.filter(organization=self.organization, pk=pk)
            .select_related("department", "designation", "manager")
            .first()
        )
        if emp is None:
            raise NotFound("Employee not found.")
        return Response(
            _jsonable(
                {
                    "employee_id": emp.pk,
                    "employee_code": emp.employee_code,
                    "name": emp.full_name,
                    "first_name": emp.first_name,
                    "work_email": emp.work_email,
                    "phone": emp.phone,
                    "status": emp.status,
                    "employment_type": emp.employment_type,
                    "date_of_joining": emp.date_of_joining,
                    "department": emp.department.name if emp.department else None,
                    "designation": emp.designation.title if emp.designation else None,
                    "manager": (
                        {"name": emp.manager.full_name, "email": emp.manager.work_email}
                        if emp.manager
                        else None
                    ),
                    "organization": {"name": self.organization.name},
                }
            )
        )


class CallbackInput(serializers.Serializer):
    event_id = serializers.UUIDField(required=False, allow_null=True)
    workflow = serializers.CharField(max_length=100)
    status = serializers.ChoiceField(choices=["success", "failed", "skipped"])
    details = serializers.JSONField(required=False, default=dict)


class CallbackView(IntegrationAPIView):
    """n8n reports the outcome of a workflow (e.g. "reminder email sent")."""

    required_permissions = {"post": [AP.WRITE_CALLBACKS]}

    @extend_schema(request=CallbackInput, responses={200: dict})
    def post(self, request: Request) -> Response:
        def handle() -> tuple[dict[str, Any], int]:
            s = CallbackInput(data=request.data)
            s.is_valid(raise_exception=True)
            data = s.validated_data
            org = self.organization
            if (
                data.get("event_id")
                and not OutboxEvent.objects.filter(organization=org, pk=data["event_id"]).exists()
            ):
                raise ValidationFailed(field_errors={"event_id": ["Unknown event."]})
            record(
                organization=org,
                actor=None,
                actor_type="api_key",
                action="automation.workflow_callback",
                entity_type="outboxevent",
                entity_id=data.get("event_id"),
                entity_label=f"{data['workflow']}: {data['status']}",
                changes={"api_key": self.api_key().prefix, "details": data.get("details", {})},
            )
            return {"received": True}, status.HTTP_200_OK

        return self.run_action(request, "callback", handle)


class PRLineIn(serializers.Serializer):
    sku = serializers.CharField(max_length=64, required=False)
    product_id = serializers.UUIDField(required=False)
    description = serializers.CharField(max_length=255, required=False, allow_blank=True)
    quantity = serializers.DecimalField(max_digits=18, decimal_places=4)
    estimated_unit_cost = serializers.DecimalField(
        max_digits=18, decimal_places=4, required=False, allow_null=True
    )


class CreatePRInput(serializers.Serializer):
    justification = serializers.CharField(required=False, allow_blank=True, default="")
    needed_by = serializers.DateField(required=False, allow_null=True)
    submit = serializers.BooleanField(default=True)
    lines = PRLineIn(many=True)


class CreatePurchaseRequestView(IntegrationAPIView):
    """Auto-reorder: n8n proposes a purchase request; people approve it in SmartBiz."""

    required_permissions = {"post": [PP.CREATE_REQUEST]}

    @extend_schema(request=CreatePRInput, responses={201: dict})
    def post(self, request: Request) -> Response:
        def handle() -> tuple[dict[str, Any], int]:
            s = CreatePRInput(data=request.data)
            s.is_valid(raise_exception=True)
            org = self.organization
            lines = []
            for i, raw in enumerate(s.validated_data["lines"]):
                product = None
                if raw.get("product_id") or raw.get("sku"):
                    flt = (
                        {"pk": raw["product_id"]} if raw.get("product_id") else {"sku": raw["sku"]}
                    )
                    product = Product.objects.filter(organization=org, **flt).first()
                    if product is None:
                        raise ValidationFailed(
                            field_errors={f"lines[{i}].sku": ["Unknown product."]}
                        )
                lines.append({**raw, "product": product})
            data = {**s.validated_data, "lines": lines}
            pr = buying.save_purchase_request(
                organization=org, actor=None, data=data, source="automation", actor_type="api_key"
            )
            if s.validated_data["submit"]:
                pr = buying.submit_purchase_request(
                    organization=org, actor=None, request_id=pr.pk, actor_type="api_key"
                )
            body = {
                "id": str(pr.pk),
                "number": pr.number,
                "status": pr.status,
                "estimated_total": str(buying.request_total(pr)),
            }
            return body, status.HTTP_201_CREATED

        return self.run_action(request, "create_purchase_request", handle)
