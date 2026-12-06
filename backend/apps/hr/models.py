"""
HR & payroll (DATABASE_SCHEMA §9).

Payroll accounting (HR-05):

    posting a run:  Dr Salaries Expense (gross)
                    Cr Salaries Payable (net pay)
                    Cr each deduction's liability account (tax, social security, loans...)
    paying a run:   Dr Salaries Payable / Cr bank or cash (payment method's account)

Nothing here assumes a country: deductions are configurable components, and
leave days are counted by the person entering them (weekends and holidays
differ by country), defaulting to calendar days.
"""

from __future__ import annotations

from typing import Any

from django.conf import settings
from django.db import models
from django.db.models import F, Q

from apps.core.documents import money_field
from apps.core.exceptions import BusinessRuleViolation
from apps.organizations.tenancy import TenantModel


class Department(TenantModel):
    name = models.CharField(max_length=150)
    manager = models.ForeignKey(
        "Employee", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "name"], name="hr_department_name_uniq")
        ]

    def __str__(self) -> str:
        return self.name


class Designation(TenantModel):
    title = models.CharField(max_length=150)

    class Meta:
        ordering = ["title"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "title"], name="hr_designation_title_uniq"
            )
        ]

    def __str__(self) -> str:
        return self.title


class EmploymentType(models.TextChoices):
    FULL_TIME = "full_time", "Full time"
    PART_TIME = "part_time", "Part time"
    CONTRACT = "contract", "Contract"
    INTERN = "intern", "Intern"


class EmployeeStatus(models.TextChoices):
    ONBOARDING = "onboarding", "Onboarding"
    ACTIVE = "active", "Active"
    ON_LEAVE = "on_leave", "On leave"
    EXITED = "exited", "Exited"


class Employee(TenantModel):
    employee_code = models.CharField(max_length=30)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    first_name = models.CharField(max_length=100)
    last_name = models.CharField(max_length=100, blank=True)
    work_email = models.EmailField(blank=True)
    phone = models.CharField(max_length=50, blank=True)
    department = models.ForeignKey(
        Department, null=True, blank=True, on_delete=models.PROTECT, related_name="employees"
    )
    designation = models.ForeignKey(
        Designation, null=True, blank=True, on_delete=models.PROTECT, related_name="employees"
    )
    manager = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="reports"
    )
    date_of_joining = models.DateField()
    date_of_exit = models.DateField(null=True, blank=True)
    employment_type = models.CharField(
        max_length=20, choices=EmploymentType.choices, default=EmploymentType.FULL_TIME
    )
    status = models.CharField(
        max_length=20, choices=EmployeeStatus.choices, default=EmployeeStatus.ONBOARDING
    )

    class Meta:
        ordering = ["first_name", "last_name"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "employee_code"], name="hr_employee_code_uniq"
            ),
            # One employee profile per user account in an organization.
            models.UniqueConstraint(
                fields=["organization", "user"],
                condition=Q(user__isnull=False),
                name="hr_employee_user_uniq",
            ),
            models.CheckConstraint(
                condition=Q(status__in=EmployeeStatus.values), name="hr_employee_status_valid"
            ),
            models.CheckConstraint(
                condition=Q(employment_type__in=EmploymentType.values),
                name="hr_employee_type_valid",
            ),
            models.CheckConstraint(
                condition=Q(date_of_exit__isnull=True) | Q(date_of_exit__gte=F("date_of_joining")),
                name="hr_employee_exit_after_join",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.employee_code} {self.full_name}"

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip()


class LeaveType(TenantModel):
    name = models.CharField(max_length=100)
    # Days per leave year (calendar year). 0 = no allowance limit (e.g. unpaid leave).
    annual_allocation = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    is_paid = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "name"], name="hr_leavetype_name_uniq"),
            models.CheckConstraint(
                condition=Q(annual_allocation__gte=0), name="hr_leavetype_alloc_ge_0"
            ),
        ]

    def __str__(self) -> str:
        return self.name


class LeaveStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    APPROVED = "approved", "Approved"
    REJECTED = "rejected", "Rejected"
    CANCELLED = "cancelled", "Cancelled"


class LeaveRequest(TenantModel):
    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name="leave_requests")
    leave_type = models.ForeignKey(LeaveType, on_delete=models.PROTECT, related_name="+")
    start_date = models.DateField()
    end_date = models.DateField()
    days = models.DecimalField(max_digits=5, decimal_places=2)
    reason = models.CharField(max_length=500, blank=True)
    status = models.CharField(
        max_length=20, choices=LeaveStatus.choices, default=LeaveStatus.PENDING
    )
    approver = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_comment = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ["-start_date", "-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(end_date__gte=F("start_date")), name="hr_leave_dates_valid"
            ),
            models.CheckConstraint(condition=Q(days__gt=0), name="hr_leave_days_gt_0"),
            models.CheckConstraint(
                condition=Q(status__in=LeaveStatus.values), name="hr_leave_status_valid"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.employee.full_name} {self.start_date} to {self.end_date}"


class ComponentType(models.TextChoices):
    EARNING = "earning", "Earning"
    DEDUCTION = "deduction", "Deduction"


class CalcType(models.TextChoices):
    FIXED = "fixed", "Fixed amount"
    PERCENT_OF_BASIC = "percent_of_basic", "Percent of basic"


class SalaryComponent(TenantModel):
    name = models.CharField(max_length=100)
    component_type = models.CharField(max_length=20, choices=ComponentType.choices)
    calc_type = models.CharField(max_length=20, choices=CalcType.choices)
    # Deductions are owed to someone (tax office, pension fund...): which liability
    # account they're credited to. Empty = the "deductions_payable" posting role.
    liability_account = models.ForeignKey(
        "finance.Account", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["component_type", "name"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "name"], name="hr_component_name_uniq"),
            models.CheckConstraint(
                condition=Q(component_type__in=ComponentType.values), name="hr_component_type_valid"
            ),
            models.CheckConstraint(
                condition=Q(calc_type__in=CalcType.values), name="hr_component_calc_valid"
            ),
        ]

    def __str__(self) -> str:
        return self.name


class SalaryStructure(TenantModel):
    employee = models.ForeignKey(
        Employee, on_delete=models.PROTECT, related_name="salary_structures"
    )
    effective_from = models.DateField()
    basic_monthly = money_field()

    class Meta:
        ordering = ["-effective_from"]
        constraints = [
            models.UniqueConstraint(
                fields=["employee", "effective_from"], name="hr_structure_effective_uniq"
            ),
            models.CheckConstraint(condition=Q(basic_monthly__gte=0), name="hr_basic_ge_0"),
        ]

    def __str__(self) -> str:
        return f"{self.employee.full_name} from {self.effective_from}"


class SalaryStructureLine(TenantModel):
    structure = models.ForeignKey(SalaryStructure, on_delete=models.CASCADE, related_name="lines")
    component = models.ForeignKey(SalaryComponent, on_delete=models.PROTECT, related_name="+")
    amount_or_percent = models.DecimalField(max_digits=18, decimal_places=4)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["structure", "component"], name="hr_structure_component_uniq"
            ),
            models.CheckConstraint(
                condition=Q(amount_or_percent__gte=0), name="hr_structure_amount_ge_0"
            ),
        ]


class PayrollStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    COMPUTED = "computed", "Computed"
    APPROVED = "approved", "Approved"
    POSTED = "posted", "Posted"


class PayrollRun(TenantModel):
    period_start = models.DateField()
    period_end = models.DateField()
    status = models.CharField(
        max_length=20, choices=PayrollStatus.choices, default=PayrollStatus.DRAFT
    )
    total_gross = money_field()
    total_deductions = money_field()
    total_net = money_field()
    computed_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    posted_at = models.DateTimeField(null=True, blank=True)
    journal_entry = models.ForeignKey(
        "finance.JournalEntry", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    # Paying the net salaries is a separate step after posting.
    paid_at = models.DateTimeField(null=True, blank=True)
    payment_date = models.DateField(null=True, blank=True)
    payment_method = models.ForeignKey(
        "finance.PaymentMethod", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    payment_entry = models.ForeignKey(
        "finance.JournalEntry", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        ordering = ["-period_start"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "period_start", "period_end"], name="hr_payroll_period_uniq"
            ),
            models.CheckConstraint(
                condition=Q(period_end__gte=F("period_start")), name="hr_payroll_period_valid"
            ),
            models.CheckConstraint(
                condition=Q(status__in=PayrollStatus.values), name="hr_payroll_status_valid"
            ),
            models.CheckConstraint(
                condition=Q(total_net=F("total_gross") - F("total_deductions")),
                name="hr_payroll_net_valid",
            ),
        ]

    def __str__(self) -> str:
        return f"Payroll {self.period_start} to {self.period_end}"


class PayslipImmutable(BusinessRuleViolation):
    code = "payslip_immutable"
    default_message = "Payslips of a posted payroll run cannot be changed."


class Payslip(TenantModel):
    payroll_run = models.ForeignKey(PayrollRun, on_delete=models.CASCADE, related_name="payslips")
    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name="payslips")
    basic = money_field()
    gross = money_field()
    deductions = money_field()
    net = money_field()
    paid_days = models.DecimalField(max_digits=5, decimal_places=2)
    period_days = models.DecimalField(max_digits=5, decimal_places=2)
    # Snapshot of the components at computation time: later salary changes
    # never rewrite history.
    breakdown = models.JSONField(default=dict)

    class Meta:
        ordering = ["employee__first_name", "employee__last_name"]
        constraints = [
            models.UniqueConstraint(
                fields=["payroll_run", "employee"], name="hr_payslip_employee_uniq"
            ),
            models.CheckConstraint(
                condition=Q(net=F("gross") - F("deductions")), name="hr_payslip_net_valid"
            ),
            models.CheckConstraint(condition=Q(net__gte=0), name="hr_payslip_net_ge_0"),
        ]

    def __str__(self) -> str:
        return f"Payslip {self.employee.full_name} {self.payroll_run.period_start}"

    def _locked(self) -> bool:
        return PayrollRun.objects.filter(
            pk=self.payroll_run_id, status=PayrollStatus.POSTED
        ).exists()

    def save(self, *args: Any, **kwargs: Any) -> None:
        if self.pk and not self._state.adding and self._locked():
            raise PayslipImmutable()
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> Any:
        if self._locked():
            raise PayslipImmutable()
        return super().delete(*args, **kwargs)
