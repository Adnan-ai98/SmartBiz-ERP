"""
Procurement API: suppliers, purchase orders, goods receipts, supplier bills, payments.

Every request that moves stock or money is wrapped in ``@idempotent``: send an
``Idempotency-Key`` header and a retried request replays the first answer
instead of posting twice. The documents' own state checks are the second line
of defence (a posted document can't be posted again).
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

from apps.core.exceptions import PermissionDenied
from apps.core.params import date_param
from apps.finance import permissions as FP
from apps.finance.services import _today
from apps.idempotency.decorators import idempotent
from apps.organizations.context import (
    TenantAPIView,
    TenantScopedViewSet,
    current_user,
    tenant_org,
    tenant_permissions,
)

from . import permissions as P
from . import selectors, services
from .models import (
    GoodsReceipt,
    PurchaseOrder,
    PurchaseRequest,
    Supplier,
    SupplierBill,
    SupplierPayment,
)
from .serializers import (
    BillDetailSerializer,
    BillFromOrderInput,
    BillInput,
    BillListSerializer,
    GoodsReceiptSerializer,
    OrderFromRequestsInput,
    PODetailSerializer,
    POInput,
    POListSerializer,
    PRDecisionInput,
    PRInput,
    PurchaseRequestSerializer,
    ReceiveInput,
    SupplierPaymentInput,
    SupplierPaymentSerializer,
    SupplierSerializer,
    VarianceDecisionInput,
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
    if p.get("supplier"):
        qs = qs.filter(supplier_id=p["supplier"])
    if p.get("payment_status") and hasattr(qs.model, "payment_status"):
        qs = qs.filter(payment_status__in=p["payment_status"].split(","))
    if s := p.get("search"):
        q = Q()
        for f in search:
            q |= Q(**{f"{f}__icontains": s})
        qs = qs.filter(q)
    return qs


_FILTERS = [OpenApiParameter(n, str) for n in ("status", "supplier", "payment_status", "search")]


# ------------------------------------------------------------------ suppliers
class SupplierViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    TenantScopedViewSet,
):
    serializer_class = SupplierSerializer
    queryset = Supplier.objects.all()
    required_permissions = {
        "list": [P.VIEW_SUPPLIER],
        "retrieve": [P.VIEW_SUPPLIER],
        "create": [P.MANAGE_SUPPLIER],
        "update": [P.MANAGE_SUPPLIER],
        "partial_update": [P.MANAGE_SUPPLIER],
        "archive": [P.MANAGE_SUPPLIER],
        "restore": [P.MANAGE_SUPPLIER],
    }

    def get_queryset(self) -> QuerySet[Supplier]:
        qs = super().get_queryset()
        p = self.request.query_params
        if self.action == "list":
            if p.get("status", "active") == "active":
                qs = qs.filter(is_active=True)
            elif p.get("status") == "archived":
                qs = qs.filter(is_active=False)
            if s := p.get("search"):
                qs = qs.filter(Q(name__icontains=s) | Q(code__icontains=s) | Q(email__icontains=s))
        return qs

    @extend_schema(parameters=[OpenApiParameter("status", str), OpenApiParameter("search", str)])
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    def perform_create(self, serializer: Any) -> None:
        serializer.instance = services.save_supplier(**_ctx(self), data=serializer.validated_data)

    def perform_update(self, serializer: Any) -> None:
        serializer.instance = services.save_supplier(
            **_ctx(self), data=serializer.validated_data, supplier=serializer.instance
        )

    def _set_active(self, active: bool) -> Response:
        obj = services.save_supplier(
            **_ctx(self), data={"is_active": active}, supplier=self.get_object()
        )
        return Response(SupplierSerializer(obj).data)

    @extend_schema(request=None, responses={200: SupplierSerializer})
    @action(detail=True, methods=["post"])
    def archive(self, request: Request, pk: Any = None) -> Response:
        return self._set_active(False)

    @extend_schema(request=None, responses={200: SupplierSerializer})
    @action(detail=True, methods=["post"])
    def restore(self, request: Request, pk: Any = None) -> Response:
        return self._set_active(True)


# ------------------------------------------------------------------ purchase orders
class PurchaseOrderViewSet(
    mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.DestroyModelMixin, TenantScopedViewSet
):
    queryset = PurchaseOrder.objects.select_related("supplier", "warehouse")
    required_permissions = {
        "list": [P.VIEW_ORDER],
        "retrieve": [P.VIEW_ORDER],
        "create": [P.CREATE_ORDER],
        "update": [P.CREATE_ORDER],
        "destroy": [P.CREATE_ORDER],
        "confirm": [P.CREATE_ORDER],
        "cancel": [P.CANCEL_ORDER],
        "receive": [P.RECEIVE_GOODS],
        "create_bill": [P.MANAGE_BILL],
    }

    def get_serializer_class(self) -> Any:
        return POListSerializer if self.action == "list" else PODetailSerializer

    def get_queryset(self) -> QuerySet[PurchaseOrder]:
        qs = super().get_queryset()
        if self.action == "list":
            qs = _list_filters(
                qs, self.request, search=("number", "supplier__name", "supplier_reference")
            )
        elif self.action == "retrieve":
            qs = qs.prefetch_related(
                "lines__product", "lines__expense_account", "lines__tax_rate", "bills"
            )
        return qs

    def _detail(self, po: PurchaseOrder, code: int = status.HTTP_200_OK) -> Response:
        return Response(PODetailSerializer(self.get_queryset().get(pk=po.pk)).data, status=code)

    @extend_schema(parameters=_FILTERS)
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    @extend_schema(request=POInput, responses={201: PODetailSerializer})
    def create(self, request: Request) -> Response:
        data = _validated(self, POInput, request.data)
        return self._detail(
            services.save_purchase_order(**_ctx(self), data=data), status.HTTP_201_CREATED
        )

    @extend_schema(request=POInput, responses={200: PODetailSerializer})
    def update(self, request: Request, pk: Any = None) -> Response:
        self.get_object()  # 404 for another organization\'s id before validating
        data = _validated(self, POInput, request.data)
        return self._detail(services.save_purchase_order(**_ctx(self), data=data, order_id=pk))

    def destroy(self, request: Request, *args: Any, pk: Any = None, **kwargs: Any) -> Response:
        services.delete_draft(**_ctx(self), model=PurchaseOrder, pk=pk)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(request=None, responses={200: PODetailSerializer})
    @action(detail=True, methods=["post"])
    @idempotent
    def confirm(self, request: Request, pk: Any = None) -> Response:
        return self._detail(services.confirm_purchase_order(**_ctx(self), order_id=pk))

    @extend_schema(request=None, responses={200: PODetailSerializer})
    @action(detail=True, methods=["post"])
    @idempotent
    def cancel(self, request: Request, pk: Any = None) -> Response:
        return self._detail(services.cancel_purchase_order(**_ctx(self), order_id=pk))

    @extend_schema(request=ReceiveInput, responses={201: GoodsReceiptSerializer})
    @action(detail=True, methods=["post"])
    @idempotent
    def receive(self, request: Request, pk: Any = None) -> Response:
        """Record and post a (possibly partial) goods receipt in one step."""
        self.get_object()  # 404 for another organization\'s id before validating
        data = _validated(self, ReceiveInput, request.data)
        with transaction.atomic():
            receipt = services.create_receipt(**_ctx(self), order_id=pk, data=data)
            receipt = services.post_receipt(**_ctx(self), receipt_id=receipt.pk)
        return Response(GoodsReceiptSerializer(receipt).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=BillFromOrderInput, responses={201: BillDetailSerializer})
    @action(detail=True, methods=["post"], url_path="create-bill")
    @idempotent
    def create_bill(self, request: Request, pk: Any = None) -> Response:
        """Draft a bill for everything received and not yet billed on this order."""
        self.get_object()  # 404 for another organization\'s id before validating
        data = _validated(self, BillFromOrderInput, request.data)
        bill = services.create_bill_from_order(**_ctx(self), order_id=pk, data=data)
        return Response(BillDetailSerializer(bill).data, status=status.HTTP_201_CREATED)


# ------------------------------------------------------------------ receipts
class GoodsReceiptViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, TenantScopedViewSet):
    serializer_class = GoodsReceiptSerializer
    queryset = GoodsReceipt.objects.select_related(
        "purchase_order__supplier", "warehouse", "journal_entry"
    ).prefetch_related("lines__product")
    required_permissions = {"list": [P.VIEW_RECEIPT], "retrieve": [P.VIEW_RECEIPT]}

    def get_queryset(self) -> QuerySet[GoodsReceipt]:
        qs = super().get_queryset()
        p = self.request.query_params
        if p.get("purchase_order"):
            qs = qs.filter(purchase_order_id=p["purchase_order"])
        if p.get("supplier"):
            qs = qs.filter(purchase_order__supplier_id=p["supplier"])
        return qs


# ------------------------------------------------------------------ bills
class SupplierBillViewSet(
    mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.DestroyModelMixin, TenantScopedViewSet
):
    queryset = SupplierBill.objects.select_related(
        "supplier",
        "purchase_order",
        "journal_entry",
        "organization",
        "variance_decided_by",
        "created_by",
        "updated_by",
    )
    required_permissions = {
        "list": [P.VIEW_BILL],
        "retrieve": [P.VIEW_BILL],
        "create": [P.MANAGE_BILL],
        "update": [P.MANAGE_BILL],
        "destroy": [P.MANAGE_BILL],
        "post_bill": [P.POST_BILL],
        "approve_variance": [P.APPROVE_PRICE_VARIANCE],
        "reject_variance": [P.APPROVE_PRICE_VARIANCE],
    }

    def get_serializer_class(self) -> Any:
        return BillListSerializer if self.action == "list" else BillDetailSerializer

    def get_queryset(self) -> QuerySet[SupplierBill]:
        qs = super().get_queryset()
        if self.action == "list":
            qs = _list_filters(
                qs, self.request, search=("number", "supplier__name", "supplier_reference")
            )
        elif self.action == "retrieve":
            qs = qs.prefetch_related(
                "lines__product",
                "lines__expense_account",
                "lines__tax_rate",
                "lines__receipt_line__receipt",
            )
        return qs

    def _detail(self, bill: SupplierBill, code: int = status.HTTP_200_OK) -> Response:
        return Response(BillDetailSerializer(self.get_queryset().get(pk=bill.pk)).data, status=code)

    @extend_schema(parameters=_FILTERS)
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    @extend_schema(request=BillInput, responses={201: BillDetailSerializer})
    def create(self, request: Request) -> Response:
        data = _validated(self, BillInput, request.data)
        return self._detail(services.save_bill(**_ctx(self), data=data), status.HTTP_201_CREATED)

    @extend_schema(request=BillInput, responses={200: BillDetailSerializer})
    def update(self, request: Request, pk: Any = None) -> Response:
        self.get_object()  # 404 for another organization\'s id before validating
        data = _validated(self, BillInput, request.data)
        return self._detail(services.save_bill(**_ctx(self), data=data, bill_id=pk))

    def destroy(self, request: Request, *args: Any, pk: Any = None, **kwargs: Any) -> Response:
        services.delete_draft(**_ctx(self), model=SupplierBill, pk=pk)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(request=None, responses={200: BillDetailSerializer})
    @action(detail=True, methods=["post"], url_path="post")
    @idempotent
    def post_bill(self, request: Request, pk: Any = None) -> Response:
        return self._detail(services.post_bill(**_ctx(self), bill_id=pk))

    def _decide_variance(self, pk: Any, approve: bool) -> Response:
        self.get_object()
        data = _validated(self, VarianceDecisionInput, self.request.data)
        return self._detail(
            services.decide_price_variance(
                **_ctx(self), bill_id=pk, approve=approve, comment=data["comment"]
            )
        )

    @extend_schema(request=VarianceDecisionInput, responses={200: BillDetailSerializer})
    @action(detail=True, methods=["post"], url_path="approve-variance")
    @idempotent
    def approve_variance(self, request: Request, pk: Any = None) -> Response:
        """D11: approve a price variance above the organization's tolerance."""
        return self._decide_variance(pk, True)

    @extend_schema(request=VarianceDecisionInput, responses={200: BillDetailSerializer})
    @action(detail=True, methods=["post"], url_path="reject-variance")
    @idempotent
    def reject_variance(self, request: Request, pk: Any = None) -> Response:
        """D11: reject a price variance (a comment is required)."""
        return self._decide_variance(pk, False)


# ------------------------------------------------------------------ payments
class SupplierPaymentViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, TenantScopedViewSet):
    serializer_class = SupplierPaymentSerializer
    queryset = SupplierPayment.objects.select_related(
        "supplier", "payment_method", "journal_entry"
    ).prefetch_related("allocations__bill")
    required_permissions = {
        "list": [P.VIEW_PAYMENT],
        "retrieve": [P.VIEW_PAYMENT],
        "create": [P.RECORD_PAYMENT],
    }

    def get_queryset(self) -> QuerySet[SupplierPayment]:
        qs = super().get_queryset()
        if self.action == "list":
            qs = _list_filters(qs, self.request, search=("number", "supplier__name", "reference"))
        return qs

    @extend_schema(parameters=_FILTERS)
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    @extend_schema(request=SupplierPaymentInput, responses={201: SupplierPaymentSerializer})
    @idempotent
    def create(self, request: Request) -> Response:
        data = _validated(self, SupplierPaymentInput, request.data)
        payment = services.record_supplier_payment(**_ctx(self), data=data)
        return Response(
            SupplierPaymentSerializer(self.get_queryset().get(pk=payment.pk)).data,
            status=status.HTTP_201_CREATED,
        )


# ------------------------------------------------------------------ reports
class PayablesReconciliationView(TenantAPIView):
    """Accounts Payable and GRNI ledger balances vs the procurement documents behind them."""

    required_permissions = {"get": [FP.VIEW_REPORTS]}

    @extend_schema(responses={200: dict})
    def get(self, request: Request) -> Response:
        return Response(selectors.payables_reconciliation(tenant_org(request)))


class APAgingView(TenantAPIView):
    """Open supplier bills by days past due (mounted at finance/reports/ap-aging/)."""

    required_permissions = {"get": [FP.VIEW_PAYABLES]}

    @extend_schema(parameters=[OpenApiParameter("as_of", str)], responses={200: dict})
    def get(self, request: Request) -> Response:
        org = tenant_org(request)
        return Response(selectors.ap_aging(org, date_param(request, "as_of") or _today(org)))


# ------------------------------------------------------------------ purchase requests
class PurchaseRequestViewSet(
    mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.DestroyModelMixin, TenantScopedViewSet
):
    """Anyone with create_purchase_request sees and edits their own requests;
    view_purchase_request sees all; approvers decide submitted ones."""

    serializer_class = PurchaseRequestSerializer
    queryset = PurchaseRequest.objects.select_related(
        "requested_by", "approved_by", "purchase_order"
    ).prefetch_related("lines__product")
    required_permissions = {
        "list": [],
        "retrieve": [],
        "create": [P.CREATE_REQUEST],
        "update": [P.CREATE_REQUEST],
        "destroy": [P.CREATE_REQUEST],
        "submit": [P.CREATE_REQUEST],
        "approve": [P.APPROVE_REQUEST],
        "reject": [P.APPROVE_REQUEST],
        "create_order": [P.CREATE_ORDER, P.APPROVE_REQUEST],
    }

    def get_queryset(self) -> QuerySet[PurchaseRequest]:
        qs = super().get_queryset()
        perms = tenant_permissions(self.request)
        if P.VIEW_REQUEST in perms or P.APPROVE_REQUEST in perms:
            pass
        elif P.CREATE_REQUEST in perms:
            qs = qs.filter(requested_by=current_user(self.request))
        else:
            raise PermissionDenied()
        if self.action in ("update", "destroy", "submit"):
            # Only the requester edits/submits their own request.
            qs = qs.filter(requested_by=current_user(self.request))
        p = self.request.query_params
        if self.action == "list":
            if p.get("status"):
                qs = qs.filter(status__in=p["status"].split(","))
            if p.get("mine") == "true":
                qs = qs.filter(requested_by=current_user(self.request))
            if s := p.get("search"):
                qs = qs.filter(Q(number__icontains=s) | Q(justification__icontains=s))
        return qs

    def _detail(self, pr: PurchaseRequest, code: int = status.HTTP_200_OK) -> Response:
        return Response(
            PurchaseRequestSerializer(PurchaseRequest.objects.get(pk=pr.pk)).data, status=code
        )

    @extend_schema(parameters=[OpenApiParameter(n, str) for n in ("status", "mine", "search")])
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    @extend_schema(request=PRInput, responses={201: PurchaseRequestSerializer})
    def create(self, request: Request) -> Response:
        data = _validated(self, PRInput, request.data)
        return self._detail(
            services.save_purchase_request(**_ctx(self), data=data), status.HTTP_201_CREATED
        )

    @extend_schema(request=PRInput, responses={200: PurchaseRequestSerializer})
    def update(self, request: Request, pk: Any = None) -> Response:
        self.get_object()
        data = _validated(self, PRInput, request.data)
        return self._detail(services.save_purchase_request(**_ctx(self), data=data, request_id=pk))

    def destroy(self, request: Request, *args: Any, pk: Any = None, **kwargs: Any) -> Response:
        self.get_object()
        services.delete_draft(**_ctx(self), model=PurchaseRequest, pk=pk)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(request=None, responses={200: PurchaseRequestSerializer})
    @action(detail=True, methods=["post"])
    @idempotent
    def submit(self, request: Request, pk: Any = None) -> Response:
        self.get_object()
        return self._detail(services.submit_purchase_request(**_ctx(self), request_id=pk))

    def _decide(self, pk: Any, approve: bool) -> Response:
        self.get_object()
        data = _validated(self, PRDecisionInput, self.request.data)
        return self._detail(
            services.decide_purchase_request(
                **_ctx(self), request_id=pk, approve=approve, comment=data["comment"]
            )
        )

    @extend_schema(request=PRDecisionInput, responses={200: PurchaseRequestSerializer})
    @action(detail=True, methods=["post"])
    @idempotent
    def approve(self, request: Request, pk: Any = None) -> Response:
        return self._decide(pk, True)

    @extend_schema(request=PRDecisionInput, responses={200: PurchaseRequestSerializer})
    @action(detail=True, methods=["post"])
    @idempotent
    def reject(self, request: Request, pk: Any = None) -> Response:
        return self._decide(pk, False)

    @extend_schema(request=OrderFromRequestsInput, responses={201: PODetailSerializer})
    @action(detail=False, methods=["post"], url_path="create-order")
    @idempotent
    def create_order(self, request: Request) -> Response:
        """Combine approved requests into one draft purchase order."""
        data = _validated(self, OrderFromRequestsInput, request.data)
        po = services.create_order_from_requests(
            **_ctx(self), request_ids=data["request_ids"], supplier=data["supplier"]
        )
        return Response(PODetailSerializer(po).data, status=status.HTTP_201_CREATED)
