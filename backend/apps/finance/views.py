from __future__ import annotations

from typing import Any

from django.db import IntegrityError, transaction
from django.db.models import Q, QuerySet
from django.utils.dateparse import parse_date
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, status
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from apps.audit.services import record
from apps.core.exceptions import NotFound, ValidationFailed
from apps.organizations.context import TenantAPIView, TenantScopedViewSet, current_user, tenant_org

from . import permissions as P
from . import selectors, services
from .models import (
    POSTING_ROLES,
    Account,
    FiscalYear,
    JournalEntry,
    PaymentMethod,
    PostingConfig,
    TaxRate,
)
from .serializers import (
    AccountSerializer,
    DraftEntryInput,
    FiscalYearSerializer,
    JournalEntrySerializer,
    PaymentMethodSerializer,
    PeriodSerializer,
    PostingConfigSerializer,
    ReverseInput,
    TaxRateSerializer,
)


def _date_param(request: Request, name: str) -> Any:
    raw = request.query_params.get(name)
    if not raw:
        return None
    d = parse_date(raw)
    if d is None:
        raise ValidationFailed(field_errors={name: ["Use YYYY-MM-DD."]})
    return d


class AccountViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    TenantScopedViewSet,
):
    serializer_class = AccountSerializer
    queryset = Account.objects.all()
    pagination_class = None  # a chart of accounts is short and the UI needs all of it
    required_permissions = {
        "list": [P.VIEW_ACCOUNTS],
        "retrieve": [P.VIEW_ACCOUNTS],
        "ledger": [P.VIEW_REPORTS],
        "create": [P.MANAGE_ACCOUNTS],
        "partial_update": [P.MANAGE_ACCOUNTS],
        "update": [P.MANAGE_ACCOUNTS],
    }

    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        org = tenant_org(request)
        data = AccountSerializer(self.get_queryset(), many=True).data
        tb = {
            r["account_id"]: r["debit"] - r["credit"] for r in selectors.trial_balance(org)["rows"]
        }
        for row, acc in zip(data, self.get_queryset(), strict=True):
            net = tb.get(str(acc.pk), 0)
            row["balance"] = str(net if acc.is_debit_normal else -net) if net else "0.00"
        return Response(data)

    def perform_create(self, serializer: Any) -> None:
        serializer.instance = services.create_account(
            organization=tenant_org(self.request),
            actor=current_user(self.request),
            data=serializer.validated_data,
        )

    def perform_update(self, serializer: Any) -> None:
        serializer.instance = services.update_account(
            organization=tenant_org(self.request),
            actor=current_user(self.request),
            account=serializer.instance,
            data=serializer.validated_data,
        )

    @extend_schema(
        parameters=[OpenApiParameter("date_from", str), OpenApiParameter("date_to", str)],
        responses={200: dict},
    )
    @action(detail=True, methods=["get"])
    def ledger(self, request: Request, pk: Any = None) -> Response:
        return Response(
            selectors.general_ledger(
                tenant_org(request),
                self.get_object(),
                _date_param(request, "date_from"),
                _date_param(request, "date_to"),
            )
        )


class FiscalYearViewSet(mixins.ListModelMixin, TenantScopedViewSet):
    serializer_class = FiscalYearSerializer
    queryset = FiscalYear.objects.prefetch_related("periods")
    pagination_class = None
    required_permissions = {"list": [P.VIEW_JOURNAL], "ensure": [P.MANAGE_PERIODS]}

    @extend_schema(
        request=None,
        parameters=[OpenApiParameter("date", str)],
        responses={200: FiscalYearSerializer},
    )
    @action(detail=False, methods=["post"])
    def ensure(self, request: Request) -> Response:
        """Create the fiscal year containing ?date= (with its 12 periods) if missing."""
        org = tenant_org(request)
        d = _date_param(request, "date") or services._today(org)
        with transaction.atomic():
            fy = services.ensure_fiscal_year(org, d)
        return Response(
            FiscalYearSerializer(FiscalYear.objects.prefetch_related("periods").get(pk=fy.pk)).data
        )


class PeriodViewSet(TenantScopedViewSet):
    serializer_class = PeriodSerializer
    queryset = FiscalYear.objects.none()
    required_permissions = {"close": [P.MANAGE_PERIODS], "reopen": [P.MANAGE_PERIODS]}

    def get_queryset(self) -> QuerySet[Any]:
        from .models import AccountingPeriod

        return AccountingPeriod.objects.filter(organization=tenant_org(self.request))

    @extend_schema(request=None, responses={200: PeriodSerializer})
    @action(detail=True, methods=["post"])
    def close(self, request: Request, pk: Any = None) -> Response:
        self.get_object()
        p = services.set_period_status(
            organization=tenant_org(request),
            actor=current_user(request),
            period_id=pk,
            status="closed",
        )
        return Response(PeriodSerializer(p).data)

    @extend_schema(request=None, responses={200: PeriodSerializer})
    @action(detail=True, methods=["post"])
    def reopen(self, request: Request, pk: Any = None) -> Response:
        self.get_object()
        p = services.set_period_status(
            organization=tenant_org(request),
            actor=current_user(request),
            period_id=pk,
            status="open",
        )
        return Response(PeriodSerializer(p).data)


class JournalEntryViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, TenantScopedViewSet):
    serializer_class = JournalEntrySerializer
    queryset = JournalEntry.objects.select_related(
        "journal", "period", "posted_by", "reverses_entry", "reversed_by_entry"
    ).prefetch_related("lines__account")
    required_permissions = {
        "list": [P.VIEW_JOURNAL],
        "retrieve": [P.VIEW_JOURNAL],
        "create": [P.CREATE_JOURNAL_ENTRY],
        "partial_update": [P.CREATE_JOURNAL_ENTRY],
        "update": [P.CREATE_JOURNAL_ENTRY],
        "destroy": [P.CREATE_JOURNAL_ENTRY],
        "post": [P.POST_JOURNAL_ENTRY],
        "reverse": [P.POST_JOURNAL_ENTRY],
    }

    @extend_schema(
        parameters=[
            OpenApiParameter(n, str)
            for n in ("status", "journal", "source_type", "date_from", "date_to", "search")
        ]
    )
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    def get_queryset(self) -> QuerySet[JournalEntry]:
        qs = super().get_queryset()
        p = self.request.query_params
        if p.get("status"):
            qs = qs.filter(status=p["status"])
        if p.get("journal"):
            qs = qs.filter(journal__code=p["journal"])
        if p.get("source_type"):
            qs = qs.filter(source_type=p["source_type"])
        if d := _date_param(self.request, "date_from"):
            qs = qs.filter(entry_date__gte=d)
        if d := _date_param(self.request, "date_to"):
            qs = qs.filter(entry_date__lte=d)
        if p.get("search"):
            qs = qs.filter(Q(number__icontains=p["search"]) | Q(memo__icontains=p["search"]))
        return qs

    @extend_schema(request=DraftEntryInput, responses={201: JournalEntrySerializer})
    def create(self, request: Request) -> Response:
        s = DraftEntryInput(data=request.data)
        s.is_valid(raise_exception=True)
        e = services.save_draft_entry(
            organization=tenant_org(request), actor=current_user(request), data=s.validated_data
        )
        return Response(JournalEntrySerializer(self.get_queryset().get(pk=e.pk)).data, status=201)

    @extend_schema(request=DraftEntryInput, responses={200: JournalEntrySerializer})
    def partial_update(self, request: Request, pk: Any = None) -> Response:
        self.get_object()
        s = DraftEntryInput(data=request.data)
        s.is_valid(raise_exception=True)
        services.save_draft_entry(
            organization=tenant_org(request),
            actor=current_user(request),
            data=s.validated_data,
            entry_id=pk,
        )
        return Response(JournalEntrySerializer(self.get_queryset().get(pk=pk)).data)

    def update(self, request: Request, pk: Any = None) -> Response:
        return self.partial_update(request, pk)

    def destroy(self, request: Request, pk: Any = None) -> Response:
        self.get_object()
        services.delete_draft_entry(
            organization=tenant_org(request), actor=current_user(request), entry_id=pk
        )
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(request=None, responses={200: JournalEntrySerializer})
    @action(detail=True, methods=["post"])
    def post(self, request: Request, pk: Any = None) -> Response:
        self.get_object()
        services.post_draft_entry(
            organization=tenant_org(request), actor=current_user(request), entry_id=pk
        )
        return Response(JournalEntrySerializer(self.get_queryset().get(pk=pk)).data)

    @extend_schema(request=ReverseInput, responses={201: JournalEntrySerializer})
    @action(detail=True, methods=["post"])
    def reverse(self, request: Request, pk: Any = None) -> Response:
        self.get_object()
        s = ReverseInput(data=request.data)
        s.is_valid(raise_exception=True)
        rev = services.reverse_journal_entry(
            organization=tenant_org(request),
            actor=current_user(request),
            entry_id=pk,
            reversal_date=s.validated_data.get("reversal_date"),
            memo=s.validated_data["memo"],
        )
        return Response(JournalEntrySerializer(self.get_queryset().get(pk=rev.pk)).data, status=201)


class _AuditedCrud(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    TenantScopedViewSet,
):
    """Simple settings tables: save + audit row, unique-name errors as 400."""

    entity_type = ""
    pagination_class = None

    def _save(self, serializer: Any, **extra: Any) -> None:
        try:
            with transaction.atomic():
                obj = serializer.save(**extra)
                record(
                    organization=tenant_org(self.request),
                    actor=current_user(self.request),
                    action=f"finance.{self.entity_type}_saved",
                    entity_type=self.entity_type,
                    entity_id=obj.pk,
                    entity_label=str(obj),
                )
        except IntegrityError as exc:
            raise ValidationFailed(field_errors={"name": ["This name is already used."]}) from exc

    def perform_create(self, serializer: Any) -> None:
        user = current_user(self.request)
        self._save(
            serializer, organization=tenant_org(self.request), created_by=user, updated_by=user
        )

    def perform_update(self, serializer: Any) -> None:
        self._save(serializer, updated_by=current_user(self.request))


class TaxRateViewSet(_AuditedCrud):
    serializer_class = TaxRateSerializer
    queryset = TaxRate.objects.all()
    entity_type = "tax_rate"
    required_permissions = {
        # Everyone selling or buying needs to pick tax rates.
        "list": [],
        "retrieve": [],
        "create": [P.MANAGE_TAX],
        "partial_update": [P.MANAGE_TAX],
        "update": [P.MANAGE_TAX],
    }


class PaymentMethodViewSet(_AuditedCrud):
    serializer_class = PaymentMethodSerializer
    queryset = PaymentMethod.objects.select_related("default_account")
    entity_type = "payment_method"
    required_permissions = {
        "list": [],
        "retrieve": [],
        "create": [P.MANAGE_PAYMENT_METHODS],
        "partial_update": [P.MANAGE_PAYMENT_METHODS],
        "update": [P.MANAGE_PAYMENT_METHODS],
    }


class PostingConfigView(TenantAPIView):
    required_permissions = {"get": [P.VIEW_ACCOUNTS], "patch": [P.MANAGE_ACCOUNTS]}

    def _payload(self, org: Any) -> dict[str, Any]:
        cfg = PostingConfig.objects.filter(organization=org).first()
        accounts = cfg.accounts if cfg else {}
        return {"roles": list(POSTING_ROLES), "accounts": accounts}

    @extend_schema(responses={200: dict})
    def get(self, request: Request) -> Response:
        return Response(self._payload(tenant_org(request)))

    @extend_schema(request=PostingConfigSerializer, responses={200: dict})
    def patch(self, request: Request) -> Response:
        s = PostingConfigSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        services.update_posting_config(
            organization=tenant_org(request),
            actor=current_user(request),
            accounts={k: str(v) for k, v in s.validated_data["accounts"].items()},
        )
        return Response(self._payload(tenant_org(request)))


class TrialBalanceView(TenantAPIView):
    required_permissions = {"get": [P.VIEW_REPORTS]}

    @extend_schema(parameters=[OpenApiParameter("as_of", str)], responses={200: dict})
    def get(self, request: Request) -> Response:
        return Response(selectors.trial_balance(tenant_org(request), _date_param(request, "as_of")))


class ProfitAndLossView(TenantAPIView):
    required_permissions = {"get": [P.VIEW_REPORTS]}

    @extend_schema(
        parameters=[OpenApiParameter("from", str), OpenApiParameter("to", str)],
        responses={200: dict},
    )
    def get(self, request: Request) -> Response:
        org = tenant_org(request)
        date_to = _date_param(request, "to") or services._today(org)
        date_from = _date_param(request, "from") or selectors.fiscal_year_start(org, date_to)
        if date_from > date_to:
            raise ValidationFailed(field_errors={"from": ["Must be on or before 'to'."]})
        return Response(selectors.profit_and_loss(org, date_from, date_to))


class BalanceSheetView(TenantAPIView):
    required_permissions = {"get": [P.VIEW_REPORTS]}

    @extend_schema(parameters=[OpenApiParameter("as_of", str)], responses={200: dict})
    def get(self, request: Request) -> Response:
        org = tenant_org(request)
        as_of = _date_param(request, "as_of") or services._today(org)
        return Response(selectors.balance_sheet(org, as_of))


def get_account_or_404(org: Any, pk: Any) -> Account:
    acc = Account.objects.filter(organization=org, pk=pk).first()
    if acc is None:
        raise NotFound("Account not found.")
    return acc
