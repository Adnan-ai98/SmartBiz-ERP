"""
Organization and administration API.

User-level endpoints (no organization header): register, my organizations,
invitation preview/accept. Tenant endpoints (X-Organization-ID required):
organization settings, members, invitations, roles, permissions, audit log,
my permissions.
"""

from __future__ import annotations

from typing import Any

from django.db.models import Count, Prefetch, QuerySet
from django.utils.dateparse import parse_date
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, status
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import User
from apps.accounts.serializers import AuthResponseSerializer
from apps.accounts.throttles import RegisterThrottle
from apps.accounts.views import auth_response
from apps.audit.models import AuditLog
from apps.core.pagination import LedgerCursorPagination

from . import admin_services as svc
from . import permissions as P
from .context import (
    TenantAPIView,
    TenantScopedViewSet,
    current_user,
    tenant_membership,
    tenant_org,
    tenant_permissions,
)
from .models import Invitation, Membership, Permission, Role
from .selectors import active_memberships_for_user
from .serializers import (
    AuditLogSerializer,
    InvitationAcceptSerializer,
    InvitationCreateSerializer,
    InvitationPreviewSerializer,
    InvitationSerializer,
    MemberRolesSerializer,
    MemberSerializer,
    MyMembershipSerializer,
    OrganizationSerializer,
    PermissionSerializer,
    RegisterSerializer,
    RoleSerializer,
    RoleWriteSerializer,
)


# ---------------------------------------------------------------- user level
class RegisterView(APIView):
    permission_classes = [AllowAny]
    authentication_classes: list = []
    throttle_classes = [RegisterThrottle]

    @extend_schema(request=RegisterSerializer, responses={201: AuthResponseSerializer})
    def post(self, request: Request) -> Response:
        s = RegisterSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        user, org = svc.register(
            email=d["email"],
            password=d["password"],
            full_name=d["full_name"],
            organization_name=d["organization_name"],
            base_currency=d["base_currency"],
            locale=d["locale"],
            timezone_name=d["timezone"],
            fiscal_year_start_month=d["fiscal_year_start_month"],
        )
        response = auth_response(user, status_code=201)
        response.data["organization_id"] = str(org.pk)
        return response


class MyOrganizationsView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(responses={200: MyMembershipSerializer(many=True)})
    def get(self, request: Request) -> Response:
        qs = active_memberships_for_user(user=current_user(request)).prefetch_related("roles")
        return Response(MyMembershipSerializer(qs, many=True).data)


class InvitationPreviewView(APIView):
    """Public: shows who invited you to what, before you accept."""

    permission_classes = [AllowAny]
    authentication_classes: list = []
    throttle_classes = [RegisterThrottle]

    @extend_schema(
        parameters=[OpenApiParameter("token", str, required=True)],
        responses={200: InvitationPreviewSerializer},
    )
    def get(self, request: Request) -> Response:
        inv = svc.lookup_invitation(token=request.query_params.get("token", ""))
        return Response(
            {
                "email": inv.email,
                "organization_name": inv.organization.name,
                "invited_by": inv.invited_by.get_full_name() if inv.invited_by else None,
                "account_exists": User.objects.filter(email__iexact=inv.email).exists(),
                "expires_at": inv.expires_at,
            }
        )


class InvitationAcceptView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [RegisterThrottle]

    @extend_schema(request=InvitationAcceptSerializer, responses={200: AuthResponseSerializer})
    def post(self, request: Request) -> Response:
        s = InvitationAcceptSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        signed_in = (
            current_user(request) if request.user and request.user.is_authenticated else None
        )
        user, m = svc.accept_invitation(
            token=s.validated_data["token"],
            user=signed_in,
            full_name=s.validated_data["full_name"],
            password=s.validated_data["password"],
        )
        response = auth_response(user)
        response.data["organization_id"] = str(m.organization_id)
        return response


# -------------------------------------------------------------- tenant level
class MyPermissionsView(TenantAPIView):
    required_permissions = {"get": []}  # any active member

    @extend_schema(responses={200: dict})
    def get(self, request: Request) -> Response:
        m = tenant_membership(request)
        return Response(
            {
                "organization_id": str(m.organization_id),
                "is_owner": m.is_owner,
                "permissions": sorted(tenant_permissions(request)),
            }
        )


class OrganizationView(TenantAPIView):
    required_permissions = {
        "get": [P.ADMIN_VIEW_ORGANIZATION],
        "patch": [P.ADMIN_MANAGE_ORGANIZATION],
    }

    @extend_schema(responses={200: OrganizationSerializer})
    def get(self, request: Request) -> Response:
        return Response(OrganizationSerializer(tenant_org(request)).data)

    @extend_schema(request=OrganizationSerializer, responses={200: OrganizationSerializer})
    def patch(self, request: Request) -> Response:
        s = OrganizationSerializer(tenant_org(request), data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        org = svc.update_organization(
            organization=tenant_org(request),
            actor=current_user(request),
            data=s.validated_data,
        )
        return Response(OrganizationSerializer(org).data)


class MemberViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, TenantScopedViewSet):
    serializer_class = MemberSerializer
    queryset = Membership.objects.select_related("user").prefetch_related("roles")
    required_permissions = {
        "list": [P.ADMIN_VIEW_MEMBERS],
        "retrieve": [P.ADMIN_VIEW_MEMBERS],
        "set_roles": [P.ADMIN_MANAGE_MEMBERS],
        "deactivate": [P.ADMIN_MANAGE_MEMBERS],
        "reactivate": [P.ADMIN_MANAGE_MEMBERS],
    }

    def get_queryset(self) -> QuerySet[Membership]:
        qs = super().get_queryset().order_by("-is_owner", "user__email")
        st = self.request.query_params.get("status")
        return qs.filter(status=st) if st else qs

    @extend_schema(request=MemberRolesSerializer, responses={200: MemberSerializer})
    @action(detail=True, methods=["post"], url_path="roles")
    def set_roles(self, request: Request, pk: Any = None) -> Response:
        self.get_object()  # 404 for other tenants before any validation
        s = MemberRolesSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        svc.set_member_roles(
            organization=tenant_org(request),
            actor=current_user(request),
            membership_id=pk,
            role_ids=s.validated_data["role_ids"],
        )
        return Response(MemberSerializer(self.get_queryset().get(pk=pk)).data)

    @extend_schema(request=None, responses={200: MemberSerializer})
    @action(detail=True, methods=["post"])
    def deactivate(self, request: Request, pk: Any = None) -> Response:
        svc.deactivate_member(
            organization=tenant_org(request), actor=current_user(request), membership_id=pk
        )
        return Response(MemberSerializer(self.get_queryset().get(pk=pk)).data)

    @extend_schema(request=None, responses={200: MemberSerializer})
    @action(detail=True, methods=["post"])
    def reactivate(self, request: Request, pk: Any = None) -> Response:
        svc.reactivate_member(
            organization=tenant_org(request), actor=current_user(request), membership_id=pk
        )
        return Response(MemberSerializer(self.get_queryset().get(pk=pk)).data)


class InvitationViewSet(mixins.ListModelMixin, TenantScopedViewSet):
    serializer_class = InvitationSerializer
    queryset = Invitation.objects.select_related("invited_by").prefetch_related("roles")
    required_permissions = {
        "list": [P.ADMIN_MANAGE_MEMBERS],
        "create": [P.ADMIN_MANAGE_MEMBERS],
        "revoke": [P.ADMIN_MANAGE_MEMBERS],
    }

    @extend_schema(request=InvitationCreateSerializer, responses={201: InvitationSerializer})
    def create(self, request: Request) -> Response:
        s = InvitationCreateSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        inv, _raw = svc.invite_member(
            organization=tenant_org(request),
            actor=current_user(request),
            email=s.validated_data["email"],
            role_ids=s.validated_data["role_ids"],
        )
        return Response(InvitationSerializer(inv).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=None, responses={200: InvitationSerializer})
    @action(detail=True, methods=["post"])
    def revoke(self, request: Request, pk: Any = None) -> Response:
        inv = svc.revoke_invitation(
            organization=tenant_org(request), actor=current_user(request), invitation_id=pk
        )
        return Response(InvitationSerializer(inv).data)


class RoleViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, TenantScopedViewSet):
    serializer_class = RoleSerializer
    queryset = Role.objects.prefetch_related(
        Prefetch("permissions", queryset=Permission.objects.only("code"))
    )
    pagination_class = None  # a handful per org; the UI wants them all
    required_permissions = {
        # Viewing roles is needed to assign them, so member managers may list too.
        "list": [],
        "retrieve": [],
        "create": [P.ADMIN_MANAGE_ROLES],
        "partial_update": [P.ADMIN_MANAGE_ROLES],
        "update": [P.ADMIN_MANAGE_ROLES],
        "destroy": [P.ADMIN_MANAGE_ROLES],
    }

    def get_queryset(self) -> QuerySet[Role]:
        return super().get_queryset().annotate(member_count=Count("memberships"))

    @extend_schema(request=RoleWriteSerializer, responses={201: RoleSerializer})
    def create(self, request: Request) -> Response:
        s = RoleWriteSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        role = svc.create_role(
            organization=tenant_org(request),
            actor=current_user(request),
            name=s.validated_data["name"],
            description=s.validated_data.get("description", ""),
            permission_codes=s.validated_data["permission_codes"],
        )
        return Response(RoleSerializer(self.get_queryset().get(pk=role.pk)).data, status=201)

    @extend_schema(request=RoleWriteSerializer, responses={200: RoleSerializer})
    def partial_update(self, request: Request, pk: Any = None) -> Response:
        self.get_object()
        s = RoleWriteSerializer(data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        svc.update_role(
            organization=tenant_org(request),
            actor=current_user(request),
            role_id=pk,
            data=s.validated_data,
        )
        return Response(RoleSerializer(self.get_queryset().get(pk=pk)).data)

    def update(self, request: Request, pk: Any = None) -> Response:
        return self.partial_update(request, pk)

    def destroy(self, request: Request, pk: Any = None) -> Response:
        svc.delete_role(organization=tenant_org(request), actor=current_user(request), role_id=pk)
        return Response(status=status.HTTP_204_NO_CONTENT)


class PermissionListView(TenantAPIView):
    required_permissions = {"get": []}

    @extend_schema(responses={200: PermissionSerializer(many=True)})
    def get(self, request: Request) -> Response:
        return Response(PermissionSerializer(Permission.objects.all(), many=True).data)


class AuditLogCursorPagination(LedgerCursorPagination):
    page_size = 50


class AuditLogViewSet(mixins.ListModelMixin, TenantScopedViewSet):
    serializer_class = AuditLogSerializer
    queryset = AuditLog.objects.select_related("actor_user")
    pagination_class = AuditLogCursorPagination
    required_permissions = {"list": [P.ADMIN_VIEW_AUDIT_LOG]}

    @extend_schema(
        parameters=[
            OpenApiParameter("actor", str),
            OpenApiParameter("entity_type", str),
            OpenApiParameter("entity_id", str),
            OpenApiParameter("action", str),
            OpenApiParameter("date_from", str),
            OpenApiParameter("date_to", str),
        ]
    )
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    def get_queryset(self) -> QuerySet[AuditLog]:
        qs = super().get_queryset()
        p = self.request.query_params
        if p.get("actor"):
            qs = qs.filter(actor_user__email__iexact=p["actor"])
        if p.get("entity_type"):
            qs = qs.filter(entity_type=p["entity_type"])
        if p.get("entity_id"):
            qs = qs.filter(entity_id=p["entity_id"])
        if p.get("action"):
            qs = qs.filter(action__startswith=p["action"])
        if p.get("date_from") and (d := parse_date(p["date_from"])):
            qs = qs.filter(created_at__date__gte=d)
        if p.get("date_to") and (d := parse_date(p["date_to"])):
            qs = qs.filter(created_at__date__lte=d)
        return qs
