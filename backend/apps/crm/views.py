"""
CRM API.

Record scope: customers are shared by everyone with crm.view_customer. Leads,
opportunities and activities are personal work queues: without
crm.view_all_records a user sees (and can open) only rows they own. A row you
cannot see returns 404, the same as a row in another organization.
"""

from __future__ import annotations

from typing import Any

from django.db.models import Count, Q, QuerySet, Sum
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from apps.organizations.context import (
    TenantScopedViewSet,
    current_user,
    tenant_org,
    tenant_permissions,
)

from . import permissions as P
from . import services
from .models import OPEN_STAGES, Activity, Contact, Customer, Lead, Opportunity, OpportunityStage
from .serializers import (
    ActivitySerializer,
    ContactSerializer,
    ConvertLeadInput,
    CustomerSerializer,
    LeadSerializer,
    LostInput,
    OpportunitySerializer,
)


def _perms(view: str, manage: str, **extra: list[str]) -> dict[str, list[str]]:
    return {
        "list": [view],
        "retrieve": [view],
        "create": [manage],
        "update": [manage],
        "partial_update": [manage],
        **extra,
    }


class _CrudViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    TenantScopedViewSet,
):
    scoped = False  # True: filter by owner unless the user may view all records
    search_fields: tuple[str, ...] = ()

    def get_queryset(self) -> QuerySet[Any]:
        qs = super().get_queryset()
        request = self.request
        if self.scoped and P.VIEW_ALL_RECORDS not in tenant_permissions(request):
            qs = qs.filter(owner=current_user(request))
        p = request.query_params
        if self.action == "list":
            if p.get("owner") == "me":
                qs = qs.filter(owner=current_user(request))
            if (s := p.get("search")) and self.search_fields:
                q = Q()
                for f in self.search_fields:
                    q |= Q(**{f"{f}__icontains": s})
                qs = qs.filter(q)
        return qs


class CustomerViewSet(_CrudViewSet):
    serializer_class = CustomerSerializer
    queryset = Customer.objects.select_related("owner")
    search_fields = ("name", "code", "email", "phone")
    required_permissions = _perms(
        P.VIEW_CUSTOMER,
        P.MANAGE_CUSTOMER,
        archive=[P.MANAGE_CUSTOMER],
        restore=[P.MANAGE_CUSTOMER],
        summary=[P.VIEW_CUSTOMER],
        contacts=[P.VIEW_CUSTOMER],
    )

    def get_queryset(self) -> QuerySet[Any]:
        qs = super().get_queryset()
        if self.action == "list":
            status = self.request.query_params.get("status", "active")
            if status in ("active", "archived"):
                qs = qs.filter(is_active=status == "active")
        return qs

    @extend_schema(parameters=[OpenApiParameter(n, str) for n in ("status", "search", "owner")])
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    def perform_create(self, serializer: Any) -> None:
        serializer.instance = services.save_customer(
            organization=tenant_org(self.request),
            actor=current_user(self.request),
            data=serializer.validated_data,
        )

    def perform_update(self, serializer: Any) -> None:
        data = dict(serializer.validated_data)
        if not data.get("code", "x"):
            data.pop("code")  # blank code on edit keeps the existing one
        serializer.instance = services.save_customer(
            organization=tenant_org(self.request),
            actor=current_user(self.request),
            data=data,
            customer=serializer.instance,
        )

    def _set_active(self, request: Request, active: bool) -> Response:
        c = services.save_customer(
            organization=tenant_org(request),
            actor=current_user(request),
            data={"is_active": active},
            customer=self.get_object(),
        )
        return Response(CustomerSerializer(c, context=self.get_serializer_context()).data)

    @extend_schema(request=None, responses={200: CustomerSerializer})
    @action(detail=True, methods=["post"])
    def archive(self, request: Request, pk: Any = None) -> Response:
        return self._set_active(request, False)

    @extend_schema(request=None, responses={200: CustomerSerializer})
    @action(detail=True, methods=["post"])
    def restore(self, request: Request, pk: Any = None) -> Response:
        return self._set_active(request, True)

    @extend_schema(responses={200: dict})
    @action(detail=True, methods=["get"])
    def summary(self, request: Request, pk: Any = None) -> Response:
        """Customer 360: contacts, pipeline, recent activity. Sales and invoices join in Phase 4."""
        customer = self.get_object()
        perms = tenant_permissions(request)
        user = current_user(request)
        opps = Opportunity.objects.filter(organization=customer.organization, customer=customer)
        acts = Activity.objects.filter(
            organization=customer.organization, related_type="customer", related_id=customer.pk
        ).select_related("owner")
        if P.VIEW_ALL_RECORDS not in perms:
            opps = opps.filter(owner=user)
            acts = acts.filter(owner=user)
        pipeline = opps.filter(stage__in=OPEN_STAGES).aggregate(
            count=Count("id"), value=Sum("expected_value")
        )
        won = opps.filter(stage=OpportunityStage.WON).aggregate(
            count=Count("id"), value=Sum("expected_value")
        )
        ctx = self.get_serializer_context()
        return Response(
            {
                "customer": CustomerSerializer(customer, context=ctx).data,
                "contacts": ContactSerializer(customer.contacts.all(), many=True).data,
                "open_pipeline": {"count": pipeline["count"], "value": pipeline["value"] or "0.00"},
                "won": {"count": won["count"], "value": won["value"] or "0.00"},
                "opportunities": OpportunitySerializer(
                    opps.select_related("customer", "owner")
                    if P.VIEW_OPPORTUNITY in perms
                    else opps.none(),
                    many=True,
                    context=ctx,
                ).data,
                "activities": ActivitySerializer(
                    acts[:20] if P.VIEW_ACTIVITY in perms else acts.none(), many=True, context=ctx
                ).data,
            }
        )

    @extend_schema(responses={200: ContactSerializer(many=True)})
    @action(detail=True, methods=["get"])
    def contacts(self, request: Request, pk: Any = None) -> Response:
        return Response(ContactSerializer(self.get_object().contacts.all(), many=True).data)


class ContactViewSet(_CrudViewSet, mixins.DestroyModelMixin):
    serializer_class = ContactSerializer
    queryset = Contact.objects.select_related("customer")
    required_permissions = _perms(P.VIEW_CUSTOMER, P.MANAGE_CUSTOMER, destroy=[P.MANAGE_CUSTOMER])

    def get_queryset(self) -> QuerySet[Any]:
        qs = super().get_queryset()
        if c := self.request.query_params.get("customer"):
            qs = qs.filter(customer_id=c)
        return qs

    def perform_create(self, serializer: Any) -> None:
        data = dict(serializer.validated_data)
        customer = data.pop("customer", None)
        if customer is None:
            from apps.core.exceptions import ValidationFailed

            raise ValidationFailed(field_errors={"customer": ["This field is required."]})
        serializer.instance = services.save_contact(
            organization=tenant_org(self.request),
            actor=current_user(self.request),
            customer=customer,
            data=data,
        )

    def perform_update(self, serializer: Any) -> None:
        data = dict(serializer.validated_data)
        data.pop("customer", None)  # a contact doesn't move between customers
        serializer.instance = services.save_contact(
            organization=tenant_org(self.request),
            actor=current_user(self.request),
            customer=serializer.instance.customer,
            data=data,
            contact=serializer.instance,
        )

    def perform_destroy(self, instance: Contact) -> None:
        from apps.audit.services import record

        record(
            organization=tenant_org(self.request),
            actor=current_user(self.request),
            action="crm.contact_deleted",
            entity_type="contact",
            entity_id=instance.pk,
            entity_label=str(instance),
        )
        instance.delete()


class LeadViewSet(_CrudViewSet):
    serializer_class = LeadSerializer
    queryset = Lead.objects.select_related("owner", "converted_customer")
    scoped = True
    search_fields = ("title", "company_name", "contact_name", "email")
    required_permissions = _perms(P.VIEW_LEAD, P.MANAGE_LEAD, convert=[P.CONVERT_LEAD])

    def get_queryset(self) -> QuerySet[Any]:
        qs = super().get_queryset()
        if self.action == "list" and (s := self.request.query_params.get("status")):
            qs = qs.filter(status=s)
        return qs

    @extend_schema(parameters=[OpenApiParameter(n, str) for n in ("status", "search", "owner")])
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    def perform_create(self, serializer: Any) -> None:
        serializer.instance = services.save_lead(
            organization=tenant_org(self.request),
            actor=current_user(self.request),
            data=serializer.validated_data,
        )

    def perform_update(self, serializer: Any) -> None:
        serializer.instance = services.save_lead(
            organization=tenant_org(self.request),
            actor=current_user(self.request),
            data=serializer.validated_data,
            lead=serializer.instance,
        )

    @extend_schema(request=ConvertLeadInput, responses={201: dict})
    @action(detail=True, methods=["post"])
    def convert(self, request: Request, pk: Any = None) -> Response:
        lead = self.get_object()
        s = ConvertLeadInput(data=request.data)
        s.is_valid(raise_exception=True)
        customer, opp = services.convert_lead(
            organization=tenant_org(request),
            actor=current_user(request),
            lead_id=lead.pk,
            **s.validated_data,
        )
        ctx = self.get_serializer_context()
        return Response(
            {
                "lead": LeadSerializer(self.get_queryset().get(pk=lead.pk), context=ctx).data,
                "customer": CustomerSerializer(customer, context=ctx).data,
                "opportunity": OpportunitySerializer(opp, context=ctx).data if opp else None,
            },
            status=201,
        )


class OpportunityViewSet(_CrudViewSet):
    serializer_class = OpportunitySerializer
    queryset = Opportunity.objects.select_related("customer", "owner")
    scoped = True
    search_fields = ("name", "customer__name")
    required_permissions = _perms(
        P.VIEW_OPPORTUNITY,
        P.MANAGE_OPPORTUNITY,
        mark_won=[P.MANAGE_OPPORTUNITY],
        mark_lost=[P.MANAGE_OPPORTUNITY],
    )

    def get_queryset(self) -> QuerySet[Any]:
        qs = super().get_queryset()
        p = self.request.query_params
        if self.action == "list":
            if p.get("stage") == "open":
                qs = qs.filter(stage__in=OPEN_STAGES)
            elif p.get("stage"):
                qs = qs.filter(stage=p["stage"])
            if p.get("customer"):
                qs = qs.filter(customer_id=p["customer"])
        return qs

    @extend_schema(
        parameters=[OpenApiParameter(n, str) for n in ("stage", "customer", "search", "owner")]
    )
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    def perform_create(self, serializer: Any) -> None:
        serializer.instance = services.save_opportunity(
            organization=tenant_org(self.request),
            actor=current_user(self.request),
            data=serializer.validated_data,
        )

    def perform_update(self, serializer: Any) -> None:
        serializer.instance = services.save_opportunity(
            organization=tenant_org(self.request),
            actor=current_user(self.request),
            data=serializer.validated_data,
            opportunity=serializer.instance,
        )

    @extend_schema(request=None, responses={200: OpportunitySerializer})
    @action(detail=True, methods=["post"], url_path="mark-won")
    def mark_won(self, request: Request, pk: Any = None) -> Response:
        opp = services.close_opportunity(
            organization=tenant_org(request),
            actor=current_user(request),
            opportunity_id=self.get_object().pk,
            won=True,
        )
        return Response(OpportunitySerializer(opp, context=self.get_serializer_context()).data)

    @extend_schema(request=LostInput, responses={200: OpportunitySerializer})
    @action(detail=True, methods=["post"], url_path="mark-lost")
    def mark_lost(self, request: Request, pk: Any = None) -> Response:
        obj = self.get_object()
        s = LostInput(data=request.data)
        s.is_valid(raise_exception=True)
        opp = services.close_opportunity(
            organization=tenant_org(request),
            actor=current_user(request),
            opportunity_id=obj.pk,
            won=False,
            reason=s.validated_data["reason"],
        )
        return Response(OpportunitySerializer(opp, context=self.get_serializer_context()).data)


class ActivityViewSet(_CrudViewSet):
    serializer_class = ActivitySerializer
    queryset = Activity.objects.select_related("owner")
    scoped = True
    search_fields = ("subject",)
    required_permissions = _perms(P.VIEW_ACTIVITY, P.MANAGE_ACTIVITY)

    def get_queryset(self) -> QuerySet[Any]:
        qs = super().get_queryset()
        p = self.request.query_params
        if self.action == "list":
            if p.get("related_type") and p.get("related_id"):
                qs = qs.filter(related_type=p["related_type"], related_id=p["related_id"])
            if p.get("is_done") in ("true", "false"):
                qs = qs.filter(is_done=p["is_done"] == "true")
        return qs

    @extend_schema(
        parameters=[
            OpenApiParameter(n, str)
            for n in ("related_type", "related_id", "is_done", "search", "owner")
        ]
    )
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    def perform_create(self, serializer: Any) -> None:
        serializer.instance = services.save_activity(
            organization=tenant_org(self.request),
            actor=current_user(self.request),
            data=serializer.validated_data,
        )

    def perform_update(self, serializer: Any) -> None:
        serializer.instance = services.save_activity(
            organization=tenant_org(self.request),
            actor=current_user(self.request),
            data=serializer.validated_data,
            activity=serializer.instance,
        )
