"""
HR & payroll API (API_DESIGN §7.6).

Salary data (structures, payroll runs, payslips) needs ``hr.view_salary`` or
``hr.manage_payroll``; employee records never include pay. Employees reach
their own payslips and leave through ``/hr/me/...``.
"""

from __future__ import annotations

from typing import Any

from django.db.models import Count, Q, QuerySet
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, status
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from apps.core.exceptions import NotFound, PermissionDenied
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
from . import services
from .models import (
    Department,
    Designation,
    Employee,
    LeaveRequest,
    LeaveType,
    PayrollRun,
    PayrollStatus,
    Payslip,
    SalaryComponent,
)
from .serializers import (
    DepartmentSerializer,
    DesignationSerializer,
    EmployeeSerializer,
    LeaveDecisionInput,
    LeaveRequestInput,
    LeaveRequestSerializer,
    LeaveTypeSerializer,
    MyLeaveRequestInput,
    OffboardInput,
    PayrollPayInput,
    PayrollRunInput,
    PayrollRunSerializer,
    PayslipSerializer,
    SalaryComponentSerializer,
    SalaryStructureInput,
    SalaryStructureSerializer,
)


def _ctx(view: Any) -> dict[str, Any]:
    return {"organization": tenant_org(view.request), "actor": current_user(view.request)}


def _validated(view: Any, serializer_class: Any, data: Any) -> dict[str, Any]:
    s = serializer_class(data=data, context=view.get_serializer_context())
    s.is_valid(raise_exception=True)
    return dict(s.validated_data)


class _SimpleCrud(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    TenantScopedViewSet,
):
    pagination_class = None  # short lookup lists
    save_fn: Any = None

    def perform_create(self, serializer: Any) -> None:
        serializer.instance = type(self).save_fn(**_ctx(self), data=serializer.validated_data)

    def perform_update(self, serializer: Any) -> None:
        serializer.instance = type(self).save_fn(
            **_ctx(self), data=serializer.validated_data, obj=serializer.instance
        )


# ------------------------------------------------------------------ org structure
_ORG_PERMS = {
    "list": [P.VIEW_EMPLOYEE],
    "retrieve": [P.VIEW_EMPLOYEE],
    "create": [P.MANAGE_ORG_STRUCTURE],
    "update": [P.MANAGE_ORG_STRUCTURE],
    "partial_update": [P.MANAGE_ORG_STRUCTURE],
    "destroy": [P.MANAGE_ORG_STRUCTURE],
}


class DepartmentViewSet(mixins.DestroyModelMixin, _SimpleCrud):
    serializer_class = DepartmentSerializer
    queryset = (
        Department.objects.select_related("manager")
        .annotate(n_employees=Count("employees", filter=~Q(employees__status="exited")))
        .order_by("name")
    )
    required_permissions = _ORG_PERMS
    save_fn = services.save_department

    def perform_destroy(self, instance: Department) -> None:
        services.delete_org_unit(**_ctx(self), obj=instance)


class DesignationViewSet(mixins.DestroyModelMixin, _SimpleCrud):
    serializer_class = DesignationSerializer
    queryset = Designation.objects.all()
    required_permissions = _ORG_PERMS
    save_fn = services.save_designation

    def perform_destroy(self, instance: Designation) -> None:
        services.delete_org_unit(**_ctx(self), obj=instance)


# ------------------------------------------------------------------ employees
class EmployeeViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    TenantScopedViewSet,
):
    serializer_class = EmployeeSerializer
    queryset = Employee.objects.select_related("department", "designation", "manager", "user")
    required_permissions = {
        "list": [P.VIEW_EMPLOYEE],
        "retrieve": [P.VIEW_EMPLOYEE],
        "create": [P.MANAGE_EMPLOYEE],
        "update": [P.MANAGE_EMPLOYEE],
        "partial_update": [P.MANAGE_EMPLOYEE],
        "offboard": [P.MANAGE_EMPLOYEE],
        "leave_balances": [P.VIEW_LEAVE],
        "salary_structures": [P.VIEW_SALARY],
        "add_salary_structure": [P.MANAGE_PAYROLL],
    }

    def get_queryset(self) -> QuerySet[Employee]:
        qs = super().get_queryset()
        p = self.request.query_params
        if self.action == "list":
            st = p.get("status", "current")
            if st == "current":
                qs = qs.exclude(status="exited")
            elif st != "all":
                qs = qs.filter(status__in=st.split(","))
            if p.get("department"):
                qs = qs.filter(department_id=p["department"])
            if s := p.get("search"):
                qs = qs.filter(
                    Q(first_name__icontains=s)
                    | Q(last_name__icontains=s)
                    | Q(employee_code__icontains=s)
                    | Q(work_email__icontains=s)
                )
        return qs

    @extend_schema(
        parameters=[OpenApiParameter(n, str) for n in ("status", "department", "search")]
    )
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    def perform_create(self, serializer: Any) -> None:
        serializer.instance = services.save_employee(**_ctx(self), data=serializer.validated_data)

    def perform_update(self, serializer: Any) -> None:
        serializer.instance = services.save_employee(
            **_ctx(self), data=serializer.validated_data, employee=serializer.instance
        )

    @extend_schema(request=OffboardInput, responses={200: EmployeeSerializer})
    @action(detail=True, methods=["post"])
    @idempotent
    def offboard(self, request: Request, pk: Any = None) -> Response:
        self.get_object()
        data = _validated(self, OffboardInput, request.data)
        emp = services.offboard_employee(**_ctx(self), employee_id=pk, exit_date=data["exit_date"])
        return Response(EmployeeSerializer(emp).data)

    @extend_schema(parameters=[OpenApiParameter("year", int)], responses={200: dict})
    @action(detail=True, methods=["get"], url_path="leave-balances")
    def leave_balances(self, request: Request, pk: Any = None) -> Response:
        emp = self.get_object()
        year = int(request.query_params.get("year") or _today(tenant_org(request)).year)
        return Response(services.leave_balances(tenant_org(request), emp, year))

    @extend_schema(responses={200: SalaryStructureSerializer(many=True)})
    @action(detail=True, methods=["get"], url_path="salary-structures")
    def salary_structures(self, request: Request, pk: Any = None) -> Response:
        emp = self.get_object()
        qs = emp.salary_structures.prefetch_related("lines__component")
        return Response(SalaryStructureSerializer(qs, many=True).data)

    @extend_schema(request=SalaryStructureInput, responses={201: SalaryStructureSerializer})
    @salary_structures.mapping.post
    def add_salary_structure(self, request: Request, pk: Any = None) -> Response:
        self.get_object()
        data = _validated(self, SalaryStructureInput, request.data)
        st = services.save_salary_structure(**_ctx(self), employee_id=pk, data=data)
        return Response(SalaryStructureSerializer(st).data, status=status.HTTP_201_CREATED)


# ------------------------------------------------------------------ leave
class LeaveTypeViewSet(_SimpleCrud):
    serializer_class = LeaveTypeSerializer
    queryset = LeaveType.objects.all()
    required_permissions = {
        "list": [],  # employees pick a type when requesting leave
        "retrieve": [],
        "create": [P.MANAGE_LEAVE],
        "update": [P.MANAGE_LEAVE],
        "partial_update": [P.MANAGE_LEAVE],
    }
    save_fn = services.save_leave_type


class LeaveRequestViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, TenantScopedViewSet):
    """HR (view_leave) sees all requests; everyone else sees their own and their
    direct reports'. Approval: the employee's manager or approve_leave."""

    serializer_class = LeaveRequestSerializer
    queryset = LeaveRequest.objects.select_related("employee", "leave_type", "approver")
    required_permissions = {
        "list": [],
        "retrieve": [],
        "create": [],
        "approve": [],
        "reject": [],
        "cancel": [],
    }

    def get_queryset(self) -> QuerySet[LeaveRequest]:
        qs = super().get_queryset()
        perms = tenant_permissions(self.request)
        if not ({P.VIEW_LEAVE, P.APPROVE_LEAVE} & perms):
            me = services.employee_for_user(tenant_org(self.request), current_user(self.request))
            if me is None:
                raise PermissionDenied()
            qs = qs.filter(Q(employee=me) | Q(employee__manager=me))
        p = self.request.query_params
        if self.action == "list":
            if p.get("status"):
                qs = qs.filter(status__in=p["status"].split(","))
            if p.get("employee"):
                qs = qs.filter(employee_id=p["employee"])
        return qs

    @extend_schema(parameters=[OpenApiParameter(n, str) for n in ("status", "employee")])
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    @extend_schema(request=LeaveRequestInput, responses={201: LeaveRequestSerializer})
    def create(self, request: Request) -> Response:
        data = _validated(self, LeaveRequestInput, request.data)
        org, user = tenant_org(request), current_user(request)
        me = services.employee_for_user(org, user)
        emp = data.pop("employee", None) or me
        if emp is None:
            raise NotFound("You don't have an employee profile here.")
        if emp != me and P.MANAGE_LEAVE not in tenant_permissions(request):
            raise PermissionDenied("Only HR can request leave for someone else.")
        req = services.request_leave(organization=org, actor=user, employee=emp, data=data)
        return Response(LeaveRequestSerializer(req).data, status=status.HTTP_201_CREATED)

    def _decide(self, pk: Any, approve: bool) -> Response:
        self.get_object()
        data = _validated(self, LeaveDecisionInput, self.request.data)
        req = services.decide_leave(
            **_ctx(self),
            permissions=tenant_permissions(self.request),
            request_id=pk,
            approve=approve,
            comment=data["comment"],
        )
        return Response(LeaveRequestSerializer(req).data)

    @extend_schema(request=LeaveDecisionInput, responses={200: LeaveRequestSerializer})
    @action(detail=True, methods=["post"])
    def approve(self, request: Request, pk: Any = None) -> Response:
        return self._decide(pk, True)

    @extend_schema(request=LeaveDecisionInput, responses={200: LeaveRequestSerializer})
    @action(detail=True, methods=["post"])
    def reject(self, request: Request, pk: Any = None) -> Response:
        return self._decide(pk, False)

    @extend_schema(request=None, responses={200: LeaveRequestSerializer})
    @action(detail=True, methods=["post"])
    def cancel(self, request: Request, pk: Any = None) -> Response:
        self.get_object()
        req = services.cancel_leave(
            **_ctx(self), permissions=tenant_permissions(request), request_id=pk
        )
        return Response(LeaveRequestSerializer(req).data)


# ------------------------------------------------------------------ payroll
class SalaryComponentViewSet(_SimpleCrud):
    serializer_class = SalaryComponentSerializer
    queryset = SalaryComponent.objects.select_related("liability_account")
    required_permissions = {
        "list": [P.MANAGE_PAYROLL],
        "retrieve": [P.MANAGE_PAYROLL],
        "create": [P.MANAGE_PAYROLL],
        "update": [P.MANAGE_PAYROLL],
        "partial_update": [P.MANAGE_PAYROLL],
    }
    save_fn = services.save_component


class PayrollRunViewSet(
    mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.DestroyModelMixin, TenantScopedViewSet
):
    serializer_class = PayrollRunSerializer
    queryset = (
        PayrollRun.objects.select_related("journal_entry", "payment_entry", "approved_by")
        .annotate(n_payslips=Count("payslips"))
        .order_by("-period_start", "-created_at")
    )
    required_permissions = {
        "list": [P.VIEW_SALARY],
        "retrieve": [P.VIEW_SALARY],
        "create": [P.MANAGE_PAYROLL],
        "destroy": [P.MANAGE_PAYROLL],
        "compute": [P.MANAGE_PAYROLL],
        "approve": [P.APPROVE_PAYROLL],
        "reopen": [P.APPROVE_PAYROLL],
        "post_run": [P.MANAGE_PAYROLL],
        "pay": [P.MANAGE_PAYROLL],
    }

    def _detail(self, run: PayrollRun, code: int = status.HTTP_200_OK) -> Response:
        return Response(PayrollRunSerializer(PayrollRun.objects.get(pk=run.pk)).data, status=code)

    @extend_schema(request=PayrollRunInput, responses={201: PayrollRunSerializer})
    def create(self, request: Request) -> Response:
        data = _validated(self, PayrollRunInput, request.data)
        return self._detail(
            services.create_payroll_run(**_ctx(self), **data), status.HTTP_201_CREATED
        )

    def destroy(self, request: Request, *args: Any, pk: Any = None, **kwargs: Any) -> Response:
        self.get_object()
        services.delete_payroll_run(**_ctx(self), run_id=pk)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(request=None, responses={200: PayrollRunSerializer})
    @action(detail=True, methods=["post"])
    @idempotent
    def compute(self, request: Request, pk: Any = None) -> Response:
        self.get_object()
        return self._detail(services.compute_payroll(**_ctx(self), run_id=pk))

    @extend_schema(request=None, responses={200: PayrollRunSerializer})
    @action(detail=True, methods=["post"])
    @idempotent
    def approve(self, request: Request, pk: Any = None) -> Response:
        self.get_object()
        return self._detail(services.approve_payroll(**_ctx(self), run_id=pk))

    @extend_schema(request=None, responses={200: PayrollRunSerializer})
    @action(detail=True, methods=["post"])
    @idempotent
    def reopen(self, request: Request, pk: Any = None) -> Response:
        self.get_object()
        return self._detail(services.reopen_payroll(**_ctx(self), run_id=pk))

    @extend_schema(request=None, responses={200: PayrollRunSerializer})
    @action(detail=True, methods=["post"], url_path="post")
    @idempotent
    def post_run(self, request: Request, pk: Any = None) -> Response:
        self.get_object()
        return self._detail(services.post_payroll(**_ctx(self), run_id=pk))

    @extend_schema(request=PayrollPayInput, responses={200: PayrollRunSerializer})
    @action(detail=True, methods=["post"])
    @idempotent
    def pay(self, request: Request, pk: Any = None) -> Response:
        self.get_object()
        data = _validated(self, PayrollPayInput, request.data)
        return self._detail(services.pay_payroll(**_ctx(self), run_id=pk, **data))


class PayslipViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, TenantScopedViewSet):
    serializer_class = PayslipSerializer
    queryset = Payslip.objects.select_related("employee", "payroll_run")
    required_permissions = {"list": [P.VIEW_SALARY], "retrieve": [P.VIEW_SALARY]}

    def get_queryset(self) -> QuerySet[Payslip]:
        qs = super().get_queryset()
        p = self.request.query_params
        if p.get("payroll_run"):
            qs = qs.filter(payroll_run_id=p["payroll_run"])
        if p.get("employee"):
            qs = qs.filter(employee_id=p["employee"])
        return qs

    @extend_schema(parameters=[OpenApiParameter(n, str) for n in ("payroll_run", "employee")])
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)


# ------------------------------------------------------------------ self-service
def _me(request: Request) -> Employee:
    emp = services.employee_for_user(tenant_org(request), current_user(request))
    if emp is None:
        raise NotFound("You don't have an employee profile in this organization.")
    return emp


class MyProfileView(TenantAPIView):
    required_permissions = {"get": []}

    @extend_schema(responses={200: EmployeeSerializer})
    def get(self, request: Request) -> Response:
        return Response(EmployeeSerializer(_me(request)).data)


class MyPayslipsView(TenantAPIView):
    """Your own payslips from posted payroll runs."""

    required_permissions = {"get": []}

    @extend_schema(responses={200: PayslipSerializer(many=True)})
    def get(self, request: Request) -> Response:
        qs = (
            Payslip.objects.filter(
                organization=tenant_org(request),
                employee=_me(request),
                payroll_run__status=PayrollStatus.POSTED,
            )
            .select_related("employee", "payroll_run")
            .order_by("-payroll_run__period_start")
        )
        return Response(PayslipSerializer(qs, many=True).data)


class MyPayslipDetailView(TenantAPIView):
    required_permissions = {"get": []}

    @extend_schema(responses={200: PayslipSerializer})
    def get(self, request: Request, pk: Any) -> Response:
        slip = (
            Payslip.objects.filter(
                organization=tenant_org(request),
                employee=_me(request),
                payroll_run__status=PayrollStatus.POSTED,
                pk=pk,
            )
            .select_related("employee", "payroll_run")
            .first()
        )
        if slip is None:
            raise NotFound("Payslip not found.")
        return Response(PayslipSerializer(slip).data)


class MyLeaveRequestsView(TenantAPIView):
    required_permissions = {"get": [], "post": []}

    @extend_schema(responses={200: LeaveRequestSerializer(many=True)})
    def get(self, request: Request) -> Response:
        qs = LeaveRequest.objects.filter(
            organization=tenant_org(request), employee=_me(request)
        ).select_related("employee", "leave_type", "approver")
        return Response(LeaveRequestSerializer(qs, many=True).data)

    @extend_schema(request=MyLeaveRequestInput, responses={201: LeaveRequestSerializer})
    def post(self, request: Request) -> Response:
        s = MyLeaveRequestInput(data=request.data, context={"request": request})
        s.is_valid(raise_exception=True)
        req = services.request_leave(
            organization=tenant_org(request),
            actor=current_user(request),
            employee=_me(request),
            data=dict(s.validated_data),
        )
        return Response(LeaveRequestSerializer(req).data, status=status.HTTP_201_CREATED)


class MyLeaveBalancesView(TenantAPIView):
    required_permissions = {"get": []}

    @extend_schema(parameters=[OpenApiParameter("year", int)], responses={200: dict})
    def get(self, request: Request) -> Response:
        org = tenant_org(request)
        year = int(request.query_params.get("year") or _today(org).year)
        return Response(services.leave_balances(org, _me(request), year))
