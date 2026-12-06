"""
Reports & dashboard API (API_DESIGN §7.8).

- ``dashboard/kpis/`` is open to every member; each KPI appears only when the
  caller holds its permission (DSH-03). Charts need their module's permission.
- Each standard report has its own endpoint (``sales-by-period/`` …); add
  ``?export=csv`` to download it directly.
- ``exports/`` runs a report (or the owner's full data export) in the
  background and gives a signed, expiring download link when it is ready.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from django.http import FileResponse, HttpResponse
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, serializers, status
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.exceptions import PermissionDenied, ValidationFailed
from apps.integrations.permissions import VIEW_DAILY_SUMMARY
from apps.integrations.selectors import daily_summary
from apps.organizations.context import (
    TenantAPIView,
    TenantScopedViewSet,
    current_user,
    tenant_membership,
    tenant_org,
    tenant_permissions,
)
from apps.organizations.services import local_today

from . import dashboard, services
from . import permissions as P
from .models import ExportStatus, ReportExport
from .registry import REPORTS, Column, run_report

RANGE_PARAMS = [OpenApiParameter("from", str), OpenApiParameter("to", str)]


def _range(request: Request) -> tuple[dt.date, dt.date]:
    org = tenant_org(request)
    today = local_today(org)
    raw = request.query_params
    try:
        d_from = dt.date.fromisoformat(raw["from"]) if raw.get("from") else today.replace(day=1)
        d_to = dt.date.fromisoformat(raw["to"]) if raw.get("to") else today
    except ValueError as exc:
        raise ValidationFailed(field_errors={"from": ["Use the format YYYY-MM-DD."]}) from exc
    if d_to < d_from:
        raise ValidationFailed(field_errors={"to": ["Must be on or after the start date."]})
    return d_from, d_to


# ------------------------------------------------------------------ dashboard
class DashboardKpisView(TenantAPIView):
    required_permissions = {"get": []}  # any member; widgets filtered by permission

    @extend_schema(parameters=RANGE_PARAMS, responses={200: dict})
    def get(self, request: Request) -> Response:
        d_from, d_to = _range(request)
        return Response(
            dashboard.kpis(tenant_org(request), tenant_permissions(request), d_from, d_to)
        )


class _ChartView(TenantAPIView):
    chart = ""

    def __init_subclass__(cls, **kw: Any) -> None:
        super().__init_subclass__(**kw)
        cls.required_permissions = {"get": [dashboard.CHART_PERMISSIONS[cls.chart]]}

    @extend_schema(parameters=RANGE_PARAMS, responses={200: dict})
    def get(self, request: Request) -> Response:
        d_from, d_to = _range(request)
        org = tenant_org(request)
        if self.chart == "sales-trend":
            data = dashboard.sales_trend(org, d_from, d_to)
        elif self.chart == "top-products":
            data = dashboard.top_products(org, d_from, d_to)
        elif self.chart == "receivables-aging":
            data = dashboard.receivables_aging(org, d_to)
        else:
            data = dashboard.expenses_by_category(org, d_from, d_to)
        return Response(data)


class SalesTrendChart(_ChartView):
    chart = "sales-trend"


class TopProductsChart(_ChartView):
    chart = "top-products"


class ReceivablesAgingChart(_ChartView):
    chart = "receivables-aging"


class ExpensesChart(_ChartView):
    chart = "expenses-by-category"


# ------------------------------------------------------------------ standard reports
def _columns(cols: list[Column]) -> list[dict[str, str]]:
    return [{"key": c.key, "label": c.label, "type": c.type} for c in cols]


class ReportCatalogView(TenantAPIView):
    """The reports this user may run (RPT-02), grouped by module in the UI."""

    required_permissions = {"get": []}

    @extend_schema(responses={200: dict})
    def get(self, request: Request) -> Response:
        perms = tenant_permissions(request)
        rows = [
            {
                "key": r.key,
                "slug": r.slug,
                "title": r.title,
                "module": r.module,
                "description": r.description,
                "params": list(r.params),
            }
            for r in REPORTS.values()
            if r.allowed(perms)
        ]
        return Response(
            {
                "reports": rows,
                "can_export_all_data": tenant_membership(request).is_owner,
                "can_export": P.EXPORT_DATA in perms,
            }
        )


class ReportView(TenantAPIView):
    """Runs one standard report. ``?export=csv`` returns a CSV file instead."""

    report_key = ""
    required_permissions = {"get": []}  # checked against the report's own permissions

    @extend_schema(
        parameters=[
            *RANGE_PARAMS,
            *[OpenApiParameter(n, str) for n in ("as_of", "grain", "warehouse", "product")],
            OpenApiParameter("export", str, enum=["csv"]),
        ],
        responses={200: dict},
    )
    def get(self, request: Request) -> Any:
        report = REPORTS[self.report_key]
        if not report.allowed(tenant_permissions(request)):
            raise PermissionDenied()
        result = run_report(tenant_org(request), report.key, request.query_params.dict())
        if request.query_params.get("export") == "csv":
            resp = HttpResponse(
                services.render_csv(result).encode("utf-8-sig"), content_type="text/csv"
            )
            stamp = local_today(tenant_org(request)).isoformat()
            resp["Content-Disposition"] = f'attachment; filename="{report.slug}-{stamp}.csv"'
            return resp
        return Response(
            {
                "key": report.key,
                "title": report.title,
                "params": result.meta.get("params", {}),
                "columns": _columns(result.columns),
                "rows": result.rows,
                "totals": result.totals,
                "meta": {k: v for k, v in result.meta.items() if k != "params"},
            }
        )


class DailySummaryView(TenantAPIView):
    required_permissions = {"get": [VIEW_DAILY_SUMMARY]}

    @extend_schema(parameters=[OpenApiParameter("date", str)], responses={200: dict})
    def get(self, request: Request) -> Response:
        org = tenant_org(request)
        raw = request.query_params.get("date")
        try:
            day = dt.date.fromisoformat(raw) if raw else local_today(org) - dt.timedelta(days=1)
        except ValueError as exc:
            raise ValidationFailed(field_errors={"date": ["Use the format YYYY-MM-DD."]}) from exc
        return Response(daily_summary(org, day))


# ------------------------------------------------------------------ exports
class ExportInput(serializers.Serializer):
    report_key = serializers.CharField(max_length=60)
    params = serializers.DictField(required=False, default=dict)
    format = serializers.ChoiceField(choices=["csv", "zip"], required=False)


class ExportSerializer(serializers.ModelSerializer):
    download_url = serializers.SerializerMethodField()

    class Meta:
        model = ReportExport
        fields = [
            "id",
            "report_key",
            "params",
            "format",
            "status",
            "filename",
            "row_count",
            "error",
            "created_at",
            "finished_at",
            "download_url",
        ]

    def get_download_url(self, obj: ReportExport) -> str | None:
        if obj.status != ExportStatus.DONE:
            return None
        token = services.download_token(obj)
        request = self.context.get("request")
        path = f"/api/v1/reports/exports/download/{token}/"
        return request.build_absolute_uri(path) if request else path


class ExportViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, TenantScopedViewSet):
    """Your own exports only; nobody sees another person's files."""

    serializer_class = ExportSerializer
    queryset = ReportExport.objects.all()
    required_permissions = {"list": [], "retrieve": [], "create": []}

    def get_queryset(self) -> Any:
        return super().get_queryset().filter(requested_by=current_user(self.request))

    @extend_schema(request=ExportInput, responses={202: ExportSerializer})
    def create(self, request: Request) -> Response:
        s = ExportInput(data=request.data)
        s.is_valid(raise_exception=True)
        perms = tenant_permissions(request)
        key = s.validated_data["report_key"]
        if key != services.ORG_EXPORT_KEY and P.EXPORT_DATA not in perms:
            raise PermissionDenied("You need permission to export reports.")
        export = services.start_export(
            organization=tenant_org(request),
            actor=current_user(request),
            membership=tenant_membership(request),
            permissions=perms,
            report_key=key,
            params=s.validated_data.get("params") or {},
        )
        export.refresh_from_db()
        return Response(
            ExportSerializer(export, context={"request": request}).data,
            status=status.HTTP_202_ACCEPTED,
        )


class ExportDownloadView(APIView):
    """Signed, expiring link (no auth header needed, so a plain browser link works).
    The token names the export and its requester; it can't be guessed or reused
    for another file, and it stops working after REPORT_EXPORT_LINK_MAX_AGE."""

    authentication_classes: list[Any] = []
    permission_classes = [AllowAny]

    @extend_schema(responses={(200, "application/octet-stream"): bytes})
    def get(self, request: Request, token: str) -> FileResponse:
        export = services.export_from_token(token)
        content_type = "application/zip" if export.format == "zip" else "text/csv"
        resp = FileResponse(
            export.file.open("rb"),
            as_attachment=True,
            filename=export.filename,
            content_type=content_type,
        )
        resp["Cache-Control"] = "private, no-store"
        return resp
