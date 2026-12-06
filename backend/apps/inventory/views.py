from __future__ import annotations

from typing import Any

from django.db import IntegrityError, transaction
from django.db.models import Q, QuerySet
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from apps.audit.services import record
from apps.core.exceptions import ValidationFailed
from apps.finance import permissions as FP
from apps.finance.views import _date_param
from apps.organizations.context import TenantAPIView, TenantScopedViewSet, current_user, tenant_org

from . import permissions as P
from . import selectors, services
from .models import Product, ProductCategory, StockMovement, UnitOfMeasure, Warehouse
from .serializers import (
    AdjustmentInput,
    CategorySerializer,
    MovementSerializer,
    OpeningInput,
    ProductSerializer,
    StockLevelSerializer,
    TransferInput,
    UnitSerializer,
    WarehouseSerializer,
)


def _perms(view: list[str], manage: list[str], **extra: list[str]) -> dict[str, list[str]]:
    return {
        "list": view,
        "retrieve": view,
        "create": manage,
        "update": manage,
        "partial_update": manage,
        **extra,
    }


class _SimpleMaster(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    TenantScopedViewSet,
):
    """Small lookup tables (categories, units): save + audit, duplicates as 400."""

    pagination_class = None
    entity_type = ""
    unique_field = "name"

    def _save(self, serializer: Any, **extra: Any) -> None:
        try:
            with transaction.atomic():
                obj = serializer.save(**extra)
                record(
                    organization=tenant_org(self.request),
                    actor=current_user(self.request),
                    action=f"inventory.{self.entity_type}_saved",
                    entity_type=self.entity_type,
                    entity_id=obj.pk,
                    entity_label=str(obj),
                )
        except IntegrityError as exc:
            raise ValidationFailed(
                field_errors={self.unique_field: ["This value is already used."]}
            ) from exc

    def perform_create(self, serializer: Any) -> None:
        user = current_user(self.request)
        self._save(
            serializer, organization=tenant_org(self.request), created_by=user, updated_by=user
        )

    def perform_update(self, serializer: Any) -> None:
        self._save(serializer, updated_by=current_user(self.request))


class CategoryViewSet(_SimpleMaster):
    serializer_class = CategorySerializer
    queryset = ProductCategory.objects.all()
    entity_type = "category"
    required_permissions = _perms([P.VIEW_PRODUCT], [P.MANAGE_PRODUCT])


class UnitViewSet(_SimpleMaster):
    serializer_class = UnitSerializer
    queryset = UnitOfMeasure.objects.all()
    entity_type = "uom"
    unique_field = "code"
    required_permissions = _perms([P.VIEW_PRODUCT], [P.MANAGE_PRODUCT])


class ProductViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    TenantScopedViewSet,
):
    serializer_class = ProductSerializer
    queryset = Product.objects.none()
    required_permissions = _perms(
        [P.VIEW_PRODUCT],
        [P.MANAGE_PRODUCT],
        archive=[P.MANAGE_PRODUCT],
        restore=[P.MANAGE_PRODUCT],
        stock=[P.VIEW_STOCK],
        movements=[P.VIEW_STOCK],
    )

    def get_queryset(self) -> QuerySet[Product]:
        qs = selectors.products_with_stock(tenant_org(self.request))
        p = self.request.query_params
        if self.action == "list":
            if p.get("status", "active") == "active":
                qs = qs.filter(is_active=True)
            elif p.get("status") == "archived":
                qs = qs.filter(is_active=False)
            if p.get("product_type"):
                qs = qs.filter(product_type=p["product_type"])
            if p.get("category"):
                qs = qs.filter(category_id=p["category"])
            if s := p.get("search"):
                qs = qs.filter(Q(sku__icontains=s) | Q(name__icontains=s) | Q(barcode=s))
        return qs.order_by("name", "sku")

    @extend_schema(
        parameters=[
            OpenApiParameter(n, str) for n in ("status", "product_type", "category", "search")
        ]
    )
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    def perform_create(self, serializer: Any) -> None:
        serializer.instance = services.save_product(
            organization=tenant_org(self.request),
            actor=current_user(self.request),
            data=serializer.validated_data,
        )

    def perform_update(self, serializer: Any) -> None:
        serializer.instance = services.save_product(
            organization=tenant_org(self.request),
            actor=current_user(self.request),
            data=serializer.validated_data,
            product=serializer.instance,
        )

    def _set_active(self, request: Request, active: bool) -> Response:
        product = self.get_object()
        services.save_product(
            organization=tenant_org(request),
            actor=current_user(request),
            data={"is_active": active},
            product=product,
        )
        return Response(ProductSerializer(self.get_queryset().get(pk=product.pk)).data)

    @extend_schema(request=None, responses={200: ProductSerializer})
    @action(detail=True, methods=["post"])
    def archive(self, request: Request, pk: Any = None) -> Response:
        return self._set_active(request, False)

    @extend_schema(request=None, responses={200: ProductSerializer})
    @action(detail=True, methods=["post"])
    def restore(self, request: Request, pk: Any = None) -> Response:
        return self._set_active(request, True)

    @extend_schema(responses={200: StockLevelSerializer(many=True)})
    @action(detail=True, methods=["get"])
    def stock(self, request: Request, pk: Any = None) -> Response:
        product = self.get_object()
        qs = selectors.stock_levels(tenant_org(request)).filter(product=product)
        return Response(StockLevelSerializer(qs, many=True).data)

    @extend_schema(responses={200: MovementSerializer(many=True)})
    @action(detail=True, methods=["get"])
    def movements(self, request: Request, pk: Any = None) -> Response:
        product = self.get_object()
        qs = StockMovement.objects.filter(
            organization=tenant_org(request), product=product
        ).select_related("product", "warehouse", "journal_entry", "created_by")
        page = self.paginate_queryset(qs)
        return self.get_paginated_response(MovementSerializer(page, many=True).data)


class WarehouseViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    TenantScopedViewSet,
):
    serializer_class = WarehouseSerializer
    queryset = Warehouse.objects.all()
    pagination_class = None
    # Anyone who can see stock needs the warehouse list for filters.
    required_permissions = _perms([P.VIEW_STOCK], [P.MANAGE_WAREHOUSE])

    def perform_create(self, serializer: Any) -> None:
        serializer.instance = services.save_warehouse(
            organization=tenant_org(self.request),
            actor=current_user(self.request),
            data=serializer.validated_data,
        )

    def perform_update(self, serializer: Any) -> None:
        serializer.instance = services.save_warehouse(
            organization=tenant_org(self.request),
            actor=current_user(self.request),
            data=serializer.validated_data,
            warehouse=serializer.instance,
        )


class StockLevelViewSet(mixins.ListModelMixin, TenantScopedViewSet):
    serializer_class = StockLevelSerializer
    queryset = Product.objects.none()
    required_permissions = {"list": [P.VIEW_STOCK]}

    def get_queryset(self) -> QuerySet[Any]:
        qs = selectors.stock_levels(tenant_org(self.request))
        p = self.request.query_params
        if p.get("warehouse"):
            qs = qs.filter(warehouse_id=p["warehouse"])
        if p.get("product"):
            qs = qs.filter(product_id=p["product"])
        if p.get("below_reorder") in ("1", "true"):
            qs = selectors.below_reorder(qs)
        if p.get("include_zero") not in ("1", "true"):
            qs = qs.exclude(quantity_on_hand=0)
        return qs

    @extend_schema(
        parameters=[
            OpenApiParameter(n, str)
            for n in ("warehouse", "product", "below_reorder", "include_zero")
        ]
    )
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)


class MovementViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, TenantScopedViewSet):
    serializer_class = MovementSerializer
    queryset = StockMovement.objects.select_related(
        "product", "warehouse", "journal_entry", "created_by"
    )
    required_permissions = {"list": [P.VIEW_STOCK], "retrieve": [P.VIEW_STOCK]}

    def get_queryset(self) -> QuerySet[StockMovement]:
        qs = super().get_queryset()
        p = self.request.query_params
        for param, field in (
            ("product", "product_id"),
            ("warehouse", "warehouse_id"),
            ("movement_type", "movement_type"),
            ("source_type", "source_type"),
        ):
            if p.get(param):
                qs = qs.filter(**{field: p[param]})
        if d := _date_param(self.request, "date_from"):
            qs = qs.filter(movement_date__gte=d)
        if d := _date_param(self.request, "date_to"):
            qs = qs.filter(movement_date__lte=d)
        return qs

    @extend_schema(
        parameters=[
            OpenApiParameter(n, str)
            for n in (
                "product",
                "warehouse",
                "movement_type",
                "source_type",
                "date_from",
                "date_to",
            )
        ]
    )
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)


def _movement_response(*movements: StockMovement, status: int = 201) -> Response:
    ids = [m.pk for m in movements]
    qs = StockMovement.objects.filter(pk__in=ids).select_related(
        "product", "warehouse", "journal_entry", "created_by"
    )
    data = MovementSerializer(sorted(qs, key=lambda m: ids.index(m.pk)), many=True).data
    return Response({"movements": data}, status=status)


class AdjustmentView(TenantAPIView):
    required_permissions = {"post": [P.ADJUST_STOCK]}

    @extend_schema(request=AdjustmentInput, responses={201: dict})
    def post(self, request: Request) -> Response:
        s = AdjustmentInput(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        mv = services.adjust_stock(
            organization=tenant_org(request),
            actor=current_user(request),
            product_id=d["product"],
            warehouse_id=d["warehouse"],
            quantity_change=d["quantity_change"],
            unit_cost=d.get("unit_cost"),
            reason=d["reason"],
            movement_date=d.get("movement_date"),
        )
        return _movement_response(mv)


class OpeningStockView(TenantAPIView):
    required_permissions = {"post": [P.RECORD_OPENING]}

    @extend_schema(request=OpeningInput, responses={201: dict})
    def post(self, request: Request) -> Response:
        s = OpeningInput(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        mv = services.record_opening_stock(
            organization=tenant_org(request),
            actor=current_user(request),
            product_id=d["product"],
            warehouse_id=d["warehouse"],
            quantity=d["quantity"],
            unit_cost=d["unit_cost"],
            movement_date=d.get("movement_date"),
        )
        return _movement_response(mv)


class TransferView(TenantAPIView):
    required_permissions = {"post": [P.TRANSFER_STOCK]}

    @extend_schema(request=TransferInput, responses={201: dict})
    def post(self, request: Request) -> Response:
        s = TransferInput(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        out, inn = services.transfer_stock(
            organization=tenant_org(request),
            actor=current_user(request),
            product_id=d["product"],
            from_warehouse_id=d["from_warehouse"],
            to_warehouse_id=d["to_warehouse"],
            quantity=d["quantity"],
            movement_date=d.get("movement_date"),
            reason=d["reason"],
        )
        return _movement_response(out, inn)


class ValuationView(TenantAPIView):
    required_permissions = {"get": [P.VIEW_VALUATION]}

    @extend_schema(parameters=[OpenApiParameter("as_of", str)], responses={200: dict})
    def get(self, request: Request) -> Response:
        return Response(selectors.valuation(tenant_org(request), _date_param(request, "as_of")))


class InventoryReconciliationView(TenantAPIView):
    """Inventory ledger account vs stock valuation. Lives under finance reports."""

    required_permissions = {"get": [FP.VIEW_REPORTS]}

    @extend_schema(parameters=[OpenApiParameter("as_of", str)], responses={200: dict})
    def get(self, request: Request) -> Response:
        return Response(
            selectors.inventory_reconciliation(tenant_org(request), _date_param(request, "as_of"))
        )
