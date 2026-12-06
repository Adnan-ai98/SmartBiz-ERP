"""
Sales API: orders, deliveries, invoices, payments, returns and credit notes.

Requests that move stock or money are wrapped in ``@idempotent`` (send an
``Idempotency-Key`` header to make retries safe). A posted document can never
be posted again, with or without the header.
"""

from __future__ import annotations

from typing import Any

from django.db import transaction
from django.db.models import Q, QuerySet
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, status
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from apps.core.params import date_param, date_range
from apps.finance import permissions as FP
from apps.finance.services import _today
from apps.idempotency.decorators import idempotent
from apps.organizations.context import TenantAPIView, TenantScopedViewSet, current_user, tenant_org

from . import permissions as P
from . import selectors, services
from .models import (
    CreditNote,
    CustomerInvoice,
    CustomerPayment,
    Delivery,
    Quotation,
    SalesOrder,
    SalesReturn,
)
from .serializers import (
    CreditInput,
    CreditNoteSerializer,
    CustomerPaymentInput,
    CustomerPaymentSerializer,
    DeliverInput,
    DeliverySerializer,
    InvoiceDetailSerializer,
    InvoiceFromOrderInput,
    InvoiceInput,
    InvoiceListSerializer,
    QuotationDetailSerializer,
    QuotationInput,
    QuotationListSerializer,
    ReturnInput,
    SalesReturnSerializer,
    SODetailSerializer,
    SOInput,
    SOListSerializer,
)


def _ctx(view: Any) -> dict[str, Any]:
    return {"organization": tenant_org(view.request), "actor": current_user(view.request)}


def _validated(view: Any, serializer_class: Any, data: Any) -> dict[str, Any]:
    s = serializer_class(data=data, context=view.get_serializer_context())
    s.is_valid(raise_exception=True)
    return dict(s.validated_data)


def _list_filters(qs: QuerySet[Any], request: Request, *, search: tuple[str, ...]) -> QuerySet[Any]:
    p = request.query_params
    if p.get("status"):
        qs = qs.filter(status=p["status"])
    if p.get("customer"):
        qs = qs.filter(customer_id=p["customer"])
    if p.get("payment_status") and hasattr(qs.model, "payment_status"):
        qs = qs.filter(payment_status__in=p["payment_status"].split(","))
    if s := p.get("search"):
        q = Q()
        for f in search:
            q |= Q(**{f"{f}__icontains": s})
        qs = qs.filter(q)
    return qs


_FILTERS = [OpenApiParameter(n, str) for n in ("status", "customer", "payment_status", "search")]


# ------------------------------------------------------------------ quotations (SAL-01)
class QuotationViewSet(
    mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.DestroyModelMixin, TenantScopedViewSet
):
    """Quotations: draft -> sent -> accepted (creates a draft order) | rejected | expired."""

    queryset = Quotation.objects.select_related(
        "customer", "warehouse", "salesperson", "sales_order"
    )
    required_permissions = {
        "list": [P.VIEW_ORDER],
        "retrieve": [P.VIEW_ORDER],
        "create": [P.CREATE_ORDER],
        "update": [P.CREATE_ORDER],
        "destroy": [P.CREATE_ORDER],
        "send": [P.CREATE_ORDER],
        "accept": [P.CREATE_ORDER],
        "reject": [P.CREATE_ORDER],
    }

    def get_serializer_class(self) -> Any:
        return QuotationListSerializer if self.action == "list" else QuotationDetailSerializer

    def get_queryset(self) -> QuerySet[Quotation]:
        qs = super().get_queryset()
        if self.action == "list":
            qs = _list_filters(
                qs, self.request, search=("number", "customer__name", "customer_reference")
            )
        elif self.action == "retrieve":
            qs = qs.prefetch_related("lines__product", "lines__tax_rate")
        return qs

    def _detail(self, q: Quotation, code: int = status.HTTP_200_OK) -> Response:
        return Response(
            QuotationDetailSerializer(
                self.get_queryset().prefetch_related("lines").get(pk=q.pk)
            ).data,
            status=code,
        )

    @extend_schema(parameters=_FILTERS)
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    @extend_schema(request=QuotationInput, responses={201: QuotationDetailSerializer})
    def create(self, request: Request) -> Response:
        data = _validated(self, QuotationInput, request.data)
        return self._detail(
            services.save_quotation(**_ctx(self), data=data), status.HTTP_201_CREATED
        )

    @extend_schema(request=QuotationInput, responses={200: QuotationDetailSerializer})
    def update(self, request: Request, pk: Any = None) -> Response:
        self.get_object()
        data = _validated(self, QuotationInput, request.data)
        return self._detail(services.save_quotation(**_ctx(self), data=data, quotation_id=pk))

    def destroy(self, request: Request, *args: Any, pk: Any = None, **kwargs: Any) -> Response:
        services.delete_draft_quotation(**_ctx(self), quotation_id=pk)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(request=None, responses={200: QuotationDetailSerializer})
    @action(detail=True, methods=["post"])
    @idempotent
    def send(self, request: Request, pk: Any = None) -> Response:
        return self._detail(services.send_quotation(**_ctx(self), quotation_id=pk))

    @extend_schema(request=None, responses={200: QuotationDetailSerializer})
    @action(detail=True, methods=["post"])
    @idempotent
    def accept(self, request: Request, pk: Any = None) -> Response:
        """Accept the quotation and create a draft sales order from it."""
        return self._detail(services.accept_quotation(**_ctx(self), quotation_id=pk))

    @extend_schema(request=None, responses={200: QuotationDetailSerializer})
    @action(detail=True, methods=["post"])
    @idempotent
    def reject(self, request: Request, pk: Any = None) -> Response:
        return self._detail(services.reject_quotation(**_ctx(self), quotation_id=pk))


# ------------------------------------------------------------------ orders
class SalesOrderViewSet(
    mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.DestroyModelMixin, TenantScopedViewSet
):
    queryset = SalesOrder.objects.select_related("customer", "warehouse", "salesperson")
    required_permissions = {
        "list": [P.VIEW_ORDER],
        "retrieve": [P.VIEW_ORDER],
        "create": [P.CREATE_ORDER],
        "update": [P.CREATE_ORDER],
        "destroy": [P.CREATE_ORDER],
        "confirm": [P.CREATE_ORDER],
        "cancel": [P.CANCEL_ORDER],
        "deliver": [P.DELIVER_ORDER],
        "create_invoice": [P.MANAGE_INVOICE],
    }

    def get_serializer_class(self) -> Any:
        return SOListSerializer if self.action == "list" else SODetailSerializer

    def get_queryset(self) -> QuerySet[SalesOrder]:
        qs = super().get_queryset()
        if self.action == "list":
            qs = _list_filters(
                qs, self.request, search=("number", "customer__name", "customer_reference")
            )
        elif self.action == "retrieve":
            qs = qs.prefetch_related("lines__product", "lines__tax_rate", "invoices", "returns")
        return qs

    def _detail(self, so: SalesOrder, code: int = status.HTTP_200_OK) -> Response:
        return Response(SODetailSerializer(self.get_queryset().get(pk=so.pk)).data, status=code)

    @extend_schema(parameters=_FILTERS)
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    @extend_schema(request=SOInput, responses={201: SODetailSerializer})
    def create(self, request: Request) -> Response:
        data = _validated(self, SOInput, request.data)
        return self._detail(
            services.save_sales_order(**_ctx(self), data=data), status.HTTP_201_CREATED
        )

    @extend_schema(request=SOInput, responses={200: SODetailSerializer})
    def update(self, request: Request, pk: Any = None) -> Response:
        self.get_object()  # 404 for another organization\'s id before validating
        data = _validated(self, SOInput, request.data)
        return self._detail(services.save_sales_order(**_ctx(self), data=data, order_id=pk))

    def destroy(self, request: Request, *args: Any, pk: Any = None, **kwargs: Any) -> Response:
        services.delete_draft(**_ctx(self), model=SalesOrder, pk=pk)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(request=None, responses={200: SODetailSerializer})
    @action(detail=True, methods=["post"])
    @idempotent
    def confirm(self, request: Request, pk: Any = None) -> Response:
        return self._detail(services.confirm_sales_order(**_ctx(self), order_id=pk))

    @extend_schema(request=None, responses={200: SODetailSerializer})
    @action(detail=True, methods=["post"])
    @idempotent
    def cancel(self, request: Request, pk: Any = None) -> Response:
        return self._detail(services.cancel_sales_order(**_ctx(self), order_id=pk))

    @extend_schema(request=DeliverInput, responses={201: DeliverySerializer})
    @action(detail=True, methods=["post"])
    @idempotent
    def deliver(self, request: Request, pk: Any = None) -> Response:
        """Record and post a (possibly partial) delivery: stock out and COGS in one step."""
        self.get_object()  # 404 for another organization\'s id before validating
        data = _validated(self, DeliverInput, request.data)
        with transaction.atomic():
            delivery = services.create_delivery(**_ctx(self), order_id=pk, data=data)
            delivery = services.post_delivery(**_ctx(self), delivery_id=delivery.pk)
        return Response(DeliverySerializer(delivery).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=InvoiceFromOrderInput, responses={201: InvoiceDetailSerializer})
    @action(detail=True, methods=["post"], url_path="create-invoice")
    @idempotent
    def create_invoice(self, request: Request, pk: Any = None) -> Response:
        """Draft an invoice for everything on the order that can be invoiced now."""
        self.get_object()  # 404 for another organization\'s id before validating
        data = _validated(self, InvoiceFromOrderInput, request.data)
        inv = services.create_invoice_from_order(**_ctx(self), order_id=pk, data=data)
        return Response(InvoiceDetailSerializer(inv).data, status=status.HTTP_201_CREATED)


# ------------------------------------------------------------------ deliveries and returns
class DeliveryViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, TenantScopedViewSet):
    serializer_class = DeliverySerializer
    queryset = Delivery.objects.select_related(
        "sales_order__customer", "warehouse", "journal_entry"
    ).prefetch_related("lines__product")
    required_permissions = {
        "list": [P.VIEW_DELIVERY],
        "retrieve": [P.VIEW_DELIVERY],
        "return_goods": [P.MANAGE_RETURN],
    }

    def get_queryset(self) -> QuerySet[Delivery]:
        qs = super().get_queryset()
        p = self.request.query_params
        if p.get("sales_order"):
            qs = qs.filter(sales_order_id=p["sales_order"])
        if p.get("customer"):
            qs = qs.filter(sales_order__customer_id=p["customer"])
        return qs

    @extend_schema(request=ReturnInput, responses={201: SalesReturnSerializer})
    @action(detail=True, methods=["post"], url_path="return")
    @idempotent
    def return_goods(self, request: Request, pk: Any = None) -> Response:
        """Receive goods back from this delivery at their original cost."""
        self.get_object()  # 404 for another organization\'s id before validating
        data = _validated(self, ReturnInput, request.data)
        with transaction.atomic():
            ret = services.create_return(**_ctx(self), delivery_id=pk, data=data)
            ret = services.post_return(**_ctx(self), return_id=ret.pk)
        return Response(SalesReturnSerializer(ret).data, status=status.HTTP_201_CREATED)


class SalesReturnViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, TenantScopedViewSet):
    serializer_class = SalesReturnSerializer
    queryset = SalesReturn.objects.select_related(
        "sales_order__customer", "delivery", "journal_entry"
    ).prefetch_related("lines__product")
    required_permissions = {"list": [P.VIEW_RETURN], "retrieve": [P.VIEW_RETURN]}


# ------------------------------------------------------------------ invoices and credit notes
class InvoiceViewSet(
    mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.DestroyModelMixin, TenantScopedViewSet
):
    queryset = CustomerInvoice.objects.select_related("customer", "sales_order", "journal_entry")
    required_permissions = {
        "list": [P.VIEW_INVOICE],
        "retrieve": [P.VIEW_INVOICE],
        "create": [P.MANAGE_INVOICE],
        "update": [P.MANAGE_INVOICE],
        "destroy": [P.MANAGE_INVOICE],
        "post_invoice": [P.POST_INVOICE],
        "credit": [P.MANAGE_CREDIT_NOTE],
    }

    def get_serializer_class(self) -> Any:
        return InvoiceListSerializer if self.action == "list" else InvoiceDetailSerializer

    def get_queryset(self) -> QuerySet[CustomerInvoice]:
        qs = super().get_queryset()
        if self.action == "list":
            qs = _list_filters(
                qs, self.request, search=("number", "customer__name", "customer_reference")
            )
            if self.request.query_params.get("sales_order"):
                qs = qs.filter(sales_order_id=self.request.query_params["sales_order"])
        elif self.action == "retrieve":
            qs = qs.prefetch_related("lines__product", "lines__tax_rate", "credit_notes")
        return qs

    def _detail(self, inv: CustomerInvoice, code: int = status.HTTP_200_OK) -> Response:
        return Response(
            InvoiceDetailSerializer(CustomerInvoice.objects.get(pk=inv.pk)).data, status=code
        )

    @extend_schema(parameters=[*_FILTERS, OpenApiParameter("sales_order", str)])
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    @extend_schema(request=InvoiceInput, responses={201: InvoiceDetailSerializer})
    def create(self, request: Request) -> Response:
        data = _validated(self, InvoiceInput, request.data)
        return self._detail(services.save_invoice(**_ctx(self), data=data), status.HTTP_201_CREATED)

    @extend_schema(request=InvoiceInput, responses={200: InvoiceDetailSerializer})
    def update(self, request: Request, pk: Any = None) -> Response:
        self.get_object()  # 404 for another organization\'s id before validating
        data = _validated(self, InvoiceInput, request.data)
        return self._detail(services.save_invoice(**_ctx(self), data=data, invoice_id=pk))

    def destroy(self, request: Request, *args: Any, pk: Any = None, **kwargs: Any) -> Response:
        services.delete_draft(**_ctx(self), model=CustomerInvoice, pk=pk)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(request=None, responses={200: InvoiceDetailSerializer})
    @action(detail=True, methods=["post"], url_path="post")
    @idempotent
    def post_invoice(self, request: Request, pk: Any = None) -> Response:
        return self._detail(services.post_invoice(**_ctx(self), invoice_id=pk))

    @extend_schema(request=CreditInput, responses={201: CreditNoteSerializer})
    @action(detail=True, methods=["post"])
    @idempotent
    def credit(self, request: Request, pk: Any = None) -> Response:
        """Issue and post a credit note against this invoice."""
        self.get_object()  # 404 for another organization\'s id before validating
        data = _validated(self, CreditInput, request.data)
        with transaction.atomic():
            cn = services.create_credit_note(**_ctx(self), invoice_id=pk, data=data)
            cn = services.post_credit_note(**_ctx(self), credit_note_id=cn.pk)
        return Response(CreditNoteSerializer(cn).data, status=status.HTTP_201_CREATED)


class CreditNoteViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, TenantScopedViewSet):
    serializer_class = CreditNoteSerializer
    queryset = CreditNote.objects.select_related(
        "invoice", "customer", "journal_entry"
    ).prefetch_related("lines")
    required_permissions = {"list": [P.VIEW_INVOICE], "retrieve": [P.VIEW_INVOICE]}


# ------------------------------------------------------------------ payments
class CustomerPaymentViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, TenantScopedViewSet):
    serializer_class = CustomerPaymentSerializer
    queryset = CustomerPayment.objects.select_related(
        "customer", "payment_method", "journal_entry"
    ).prefetch_related("allocations__invoice")
    required_permissions = {
        "list": [P.VIEW_PAYMENT],
        "retrieve": [P.VIEW_PAYMENT],
        "create": [P.RECORD_PAYMENT],
    }

    def get_queryset(self) -> QuerySet[CustomerPayment]:
        qs = super().get_queryset()
        if self.action == "list":
            qs = _list_filters(qs, self.request, search=("number", "customer__name", "reference"))
        return qs

    @extend_schema(parameters=_FILTERS)
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    @extend_schema(request=CustomerPaymentInput, responses={201: CustomerPaymentSerializer})
    @idempotent
    def create(self, request: Request) -> Response:
        data = _validated(self, CustomerPaymentInput, request.data)
        payment = services.record_customer_payment(**_ctx(self), data=data)
        return Response(
            CustomerPaymentSerializer(self.get_queryset().get(pk=payment.pk)).data,
            status=status.HTTP_201_CREATED,
        )


# ------------------------------------------------------------------ reports
class ReceivablesReconciliationView(TenantAPIView):
    """Accounts Receivable ledger balance vs the open balance of posted invoices."""

    required_permissions = {"get": [FP.VIEW_REPORTS]}

    @extend_schema(responses={200: dict})
    def get(self, request: Request) -> Response:
        return Response(selectors.receivables_reconciliation(tenant_org(request)))


class ARAgingView(TenantAPIView):
    """Open customer invoices by days past due (mounted at finance/reports/ar-aging/)."""

    required_permissions = {"get": [FP.VIEW_RECEIVABLES]}

    @extend_schema(parameters=[OpenApiParameter("as_of", str)], responses={200: dict})
    def get(self, request: Request) -> Response:
        org = tenant_org(request)
        return Response(selectors.ar_aging(org, date_param(request, "as_of") or _today(org)))


class SalesSummaryView(TenantAPIView):
    """Revenue, invoices, orders, top products and customers for a date range."""

    required_permissions = {"get": [P.VIEW_REPORTS]}

    @extend_schema(
        parameters=[OpenApiParameter("from", str), OpenApiParameter("to", str)],
        responses={200: dict},
    )
    def get(self, request: Request) -> Response:
        org = tenant_org(request)
        today = _today(org)
        date_from, date_to = date_range(request, today.replace(day=1), today)
        return Response(
            {
                **selectors.sales_summary(org, date_from, date_to),
                "top_products": selectors.top_products(org, date_from, date_to, limit=5),
                "top_customers": selectors.top_customers(org, date_from, date_to, limit=5),
            }
        )
