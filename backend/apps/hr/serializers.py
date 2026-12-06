from __future__ import annotations

from typing import Any

from django.contrib.auth import get_user_model
from rest_framework import serializers

from apps.finance.models import Account, PaymentMethod
from apps.organizations.tenancy import TenantPrimaryKeyRelatedField

from .models import (
    Department,
    Designation,
    Employee,
    LeaveRequest,
    LeaveType,
    PayrollRun,
    Payslip,
    SalaryComponent,
    SalaryStructure,
    SalaryStructureLine,
)


def _emp_ref(e: Employee | None) -> dict[str, Any] | None:
    if e is None:
        return None
    return {"id": str(e.pk), "employee_code": e.employee_code, "name": e.full_name}


class DepartmentSerializer(serializers.ModelSerializer):
    manager = TenantPrimaryKeyRelatedField(
        queryset=Employee.objects.all(), required=False, allow_null=True
    )
    manager_name = serializers.SerializerMethodField()
    employee_count = serializers.SerializerMethodField()

    class Meta:
        model = Department
        fields = ["id", "name", "manager", "manager_name", "employee_count"]

    def get_manager_name(self, obj: Department) -> str | None:
        return obj.manager.full_name if obj.manager else None

    def get_employee_count(self, obj: Department) -> int:
        if hasattr(obj, "n_employees"):
            return int(obj.n_employees)
        return obj.employees.exclude(status="exited").count()


class DesignationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Designation
        fields = ["id", "title"]


class OrgUserField(serializers.PrimaryKeyRelatedField):
    """A user id; the service checks the user is a member of this organization."""

    def get_queryset(self) -> Any:
        return get_user_model().objects.all()


class EmployeeSerializer(serializers.ModelSerializer):
    employee_code = serializers.CharField(max_length=30, required=False, allow_blank=True)
    department = TenantPrimaryKeyRelatedField(
        queryset=Department.objects.all(), required=False, allow_null=True
    )
    designation = TenantPrimaryKeyRelatedField(
        queryset=Designation.objects.all(), required=False, allow_null=True
    )
    manager = TenantPrimaryKeyRelatedField(
        queryset=Employee.objects.all(), required=False, allow_null=True
    )
    user = OrgUserField(required=False, allow_null=True)
    full_name = serializers.CharField(read_only=True)
    department_name = serializers.SerializerMethodField()
    designation_title = serializers.SerializerMethodField()
    manager_name = serializers.SerializerMethodField()
    user_email = serializers.SerializerMethodField()

    class Meta:
        model = Employee
        fields = [
            "id",
            "employee_code",
            "first_name",
            "last_name",
            "full_name",
            "work_email",
            "phone",
            "department",
            "department_name",
            "designation",
            "designation_title",
            "manager",
            "manager_name",
            "user",
            "user_email",
            "date_of_joining",
            "date_of_exit",
            "employment_type",
            "status",
            "created_at",
        ]
        read_only_fields = ["date_of_exit"]

    def get_department_name(self, obj: Employee) -> str | None:
        return obj.department.name if obj.department else None

    def get_designation_title(self, obj: Employee) -> str | None:
        return obj.designation.title if obj.designation else None

    def get_manager_name(self, obj: Employee) -> str | None:
        return obj.manager.full_name if obj.manager else None

    def get_user_email(self, obj: Employee) -> str | None:
        return obj.user.email if obj.user else None


class OffboardInput(serializers.Serializer):
    exit_date = serializers.DateField()


class LeaveTypeSerializer(serializers.ModelSerializer):
    class Meta:
        model = LeaveType
        fields = ["id", "name", "annual_allocation", "is_paid", "is_active"]


class LeaveRequestInput(serializers.Serializer):
    employee = TenantPrimaryKeyRelatedField(
        queryset=Employee.objects.all(), required=False, allow_null=True
    )
    leave_type = TenantPrimaryKeyRelatedField(queryset=LeaveType.objects.all())
    start_date = serializers.DateField()
    end_date = serializers.DateField()
    days = serializers.DecimalField(max_digits=5, decimal_places=2, required=False, allow_null=True)
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True)


class MyLeaveRequestInput(LeaveRequestInput):
    employee = None  # type: ignore[assignment]


class LeaveDecisionInput(serializers.Serializer):
    comment = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")


class LeaveRequestSerializer(serializers.ModelSerializer):
    employee = serializers.SerializerMethodField()
    leave_type = serializers.SerializerMethodField()
    approver = serializers.SerializerMethodField()

    class Meta:
        model = LeaveRequest
        fields = [
            "id",
            "employee",
            "leave_type",
            "start_date",
            "end_date",
            "days",
            "reason",
            "status",
            "approver",
            "decided_at",
            "decision_comment",
            "created_at",
        ]

    def get_employee(self, obj: LeaveRequest) -> dict[str, Any] | None:
        return _emp_ref(obj.employee)

    def get_leave_type(self, obj: LeaveRequest) -> dict[str, Any]:
        return {
            "id": str(obj.leave_type_id),
            "name": obj.leave_type.name,
            "is_paid": obj.leave_type.is_paid,
        }

    def get_approver(self, obj: LeaveRequest) -> str | None:
        return (obj.approver.full_name or obj.approver.email) if obj.approver else None


class SalaryComponentSerializer(serializers.ModelSerializer):
    liability_account = TenantPrimaryKeyRelatedField(
        queryset=Account.objects.all(), required=False, allow_null=True
    )

    class Meta:
        model = SalaryComponent
        fields = ["id", "name", "component_type", "calc_type", "liability_account", "is_active"]


class StructureLineInput(serializers.Serializer):
    component = TenantPrimaryKeyRelatedField(queryset=SalaryComponent.objects.all())
    amount_or_percent = serializers.DecimalField(max_digits=18, decimal_places=4)


class SalaryStructureInput(serializers.Serializer):
    effective_from = serializers.DateField()
    basic_monthly = serializers.DecimalField(max_digits=18, decimal_places=2, min_value=0)
    lines = StructureLineInput(many=True, required=False)


class StructureLineSerializer(serializers.ModelSerializer):
    component = serializers.SerializerMethodField()

    class Meta:
        model = SalaryStructureLine
        fields = ["id", "component", "amount_or_percent"]

    def get_component(self, obj: SalaryStructureLine) -> dict[str, Any]:
        c = obj.component
        return {
            "id": str(c.pk),
            "name": c.name,
            "component_type": c.component_type,
            "calc_type": c.calc_type,
        }


class SalaryStructureSerializer(serializers.ModelSerializer):
    lines = StructureLineSerializer(many=True, read_only=True)

    class Meta:
        model = SalaryStructure
        fields = ["id", "effective_from", "basic_monthly", "lines", "created_at"]


class PayrollRunInput(serializers.Serializer):
    period_start = serializers.DateField()
    period_end = serializers.DateField()


class PayrollPayInput(serializers.Serializer):
    payment_method = TenantPrimaryKeyRelatedField(queryset=PaymentMethod.objects.all())
    payment_date = serializers.DateField(required=False, allow_null=True)


class PayrollRunSerializer(serializers.ModelSerializer):
    employee_count = serializers.SerializerMethodField()
    journal_entry = serializers.SerializerMethodField()
    payment_entry = serializers.SerializerMethodField()
    approved_by = serializers.SerializerMethodField()

    class Meta:
        model = PayrollRun
        fields = [
            "id",
            "period_start",
            "period_end",
            "status",
            "total_gross",
            "total_deductions",
            "total_net",
            "employee_count",
            "computed_at",
            "approved_by",
            "approved_at",
            "posted_at",
            "journal_entry",
            "paid_at",
            "payment_date",
            "payment_entry",
            "created_at",
        ]

    def get_employee_count(self, obj: PayrollRun) -> int:
        if hasattr(obj, "n_payslips"):
            return int(obj.n_payslips)
        return obj.payslips.count()

    def _entry(self, e: Any) -> dict[str, Any] | None:
        return {"id": str(e.pk), "number": e.number} if e else None

    def get_journal_entry(self, obj: PayrollRun) -> dict[str, Any] | None:
        return self._entry(obj.journal_entry)

    def get_payment_entry(self, obj: PayrollRun) -> dict[str, Any] | None:
        return self._entry(obj.payment_entry)

    def get_approved_by(self, obj: PayrollRun) -> str | None:
        return (obj.approved_by.full_name or obj.approved_by.email) if obj.approved_by else None


class PayslipSerializer(serializers.ModelSerializer):
    employee = serializers.SerializerMethodField()
    period_start = serializers.DateField(source="payroll_run.period_start", read_only=True)
    period_end = serializers.DateField(source="payroll_run.period_end", read_only=True)
    run_status = serializers.CharField(source="payroll_run.status", read_only=True)

    class Meta:
        model = Payslip
        fields = [
            "id",
            "payroll_run",
            "employee",
            "period_start",
            "period_end",
            "run_status",
            "basic",
            "gross",
            "deductions",
            "net",
            "paid_days",
            "period_days",
            "breakdown",
        ]

    def get_employee(self, obj: Payslip) -> dict[str, Any] | None:
        return _emp_ref(obj.employee)
