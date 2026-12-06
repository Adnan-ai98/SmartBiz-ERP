"""
HR services: employees, leave and payroll. Every write is audited, and payroll
posting goes through the finance posting service in the same transaction.
"""

from __future__ import annotations

import calendar
import datetime as dt
from collections import defaultdict
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from django.db import IntegrityError, transaction
from django.db.models import Q, Sum
from django.utils import timezone

from apps.audit.services import record
from apps.automation.services import emit_event
from apps.core.exceptions import (
    BusinessRuleViolation,
    InvalidStateTransition,
    NotFound,
    PermissionDenied,
    ValidationFailed,
)
from apps.core.money import ZERO, quantize_money, to_decimal
from apps.finance import services as ledger
from apps.finance.models import Account, AccountType, PaymentMethod
from apps.organizations.models import Membership
from apps.organizations.services import next_code

from .models import (
    CalcType,
    ComponentType,
    Department,
    Designation,
    Employee,
    EmployeeStatus,
    LeaveRequest,
    LeaveStatus,
    LeaveType,
    PayrollRun,
    PayrollStatus,
    Payslip,
    SalaryComponent,
    SalaryStructure,
    SalaryStructureLine,
)

if TYPE_CHECKING:
    from apps.accounts.models import User
    from apps.organizations.models import Organization


class LeaveOverlap(BusinessRuleViolation):
    code = "leave_overlap"
    default_message = "This leave overlaps another pending or approved request."


class InsufficientLeaveBalance(BusinessRuleViolation):
    code = "insufficient_leave_balance"
    default_message = "Not enough leave balance for this request."


class PayrollOverlap(BusinessRuleViolation):
    code = "payroll_overlap"
    default_message = "Another payroll run already covers part of this period."


class NothingToPay(BusinessRuleViolation):
    code = "payroll_empty"
    default_message = "No employee has a salary structure for this period."


# ------------------------------------------------------------------ helpers
def _get(model: Any, organization: Organization, pk: Any, label: str, *, lock: bool = False) -> Any:
    qs = model.objects.filter(organization=organization, pk=pk)
    if lock:
        qs = qs.select_for_update()
    obj = qs.first()
    if obj is None:
        raise NotFound(f"{label} not found.")
    return obj


def _same_org(organization: Organization, obj: Any, field: str) -> Any:
    if obj is not None and obj.organization_id != organization.pk:
        raise ValidationFailed(field_errors={field: ["Not found."]})
    return obj


def _audit(
    organization: Organization, actor: User | None, action: str, obj: Any, **changes: Any
) -> None:
    record(
        organization=organization,
        actor=actor,
        action=f"hr.{action}",
        entity_type=obj._meta.model_name,
        entity_id=obj.pk,
        entity_label=str(obj),
        changes=changes,
    )


def _save(obj: Any, field: str, message: str) -> None:
    try:
        with transaction.atomic():
            obj.save()
    except IntegrityError as exc:
        raise ValidationFailed(field_errors={field: [message]}) from exc


# ------------------------------------------------------------------ org structure
@transaction.atomic
def save_department(
    *, organization: Organization, actor: User, data: dict[str, Any], obj: Department | None = None
) -> Department:
    dept = obj or Department(organization=organization, created_by=actor)
    manager = _same_org(organization, data.get("manager"), "manager")
    dept.name = data.get("name", dept.name)
    if "manager" in data:
        dept.manager = manager
    dept.updated_by = actor
    _save(dept, "name", "A department with this name already exists.")
    _audit(organization, actor, "department_saved", dept)
    return dept


@transaction.atomic
def save_designation(
    *, organization: Organization, actor: User, data: dict[str, Any], obj: Designation | None = None
) -> Designation:
    des = obj or Designation(organization=organization, created_by=actor)
    des.title = data.get("title", des.title)
    des.updated_by = actor
    _save(des, "title", "A designation with this title already exists.")
    _audit(organization, actor, "designation_saved", des)
    return des


@transaction.atomic
def delete_org_unit(*, organization: Organization, actor: User, obj: Any) -> None:
    if obj.employees.exists():
        raise BusinessRuleViolation(
            "Employees are still assigned to it. Move them first.", code="in_use"
        )
    _audit(organization, actor, f"{obj._meta.model_name}_deleted", obj)
    obj.delete()


# ------------------------------------------------------------------ employees
EMPLOYEE_FIELDS = (
    "first_name",
    "last_name",
    "work_email",
    "phone",
    "date_of_joining",
    "employment_type",
    "status",
)


def _check_user(organization: Organization, user: Any) -> None:
    if user is None:
        return
    if not Membership.objects.filter(
        organization=organization, user=user, status=Membership.Status.ACTIVE
    ).exists():
        raise ValidationFailed(field_errors={"user": ["This user is not a member here."]})


@transaction.atomic
def save_employee(
    *,
    organization: Organization,
    actor: User,
    data: dict[str, Any],
    employee: Employee | None = None,
) -> Employee:
    creating = employee is None
    emp = employee or Employee(organization=organization, created_by=actor)
    if emp.status == EmployeeStatus.EXITED and not creating:
        raise InvalidStateTransition("This employee has left. Their record can't be edited.")
    for field in ("department", "designation", "manager", "user"):
        if field in data:
            setattr(
                emp,
                field,
                _same_org(organization, data[field], field) if field != "user" else data[field],
            )
    if "user" in data:
        _check_user(organization, data["user"])
    if emp.manager_id and emp.pk and emp.manager_id == emp.pk:
        raise ValidationFailed(field_errors={"manager": ["An employee can't manage themselves."]})
    for field in EMPLOYEE_FIELDS:
        if field in data:
            setattr(emp, field, data[field])
    if emp.status == EmployeeStatus.EXITED:
        raise ValidationFailed(
            field_errors={"status": ["Use offboarding to mark someone as left."]}
        )
    if creating:
        emp.employee_code = data.get("employee_code") or next_code(
            organization=organization, doc_type="employee", prefix="EMP"
        )
    emp.updated_by = actor
    try:
        with transaction.atomic():
            emp.save()
    except IntegrityError as exc:
        msg = str(exc)
        field = "user" if "user" in msg else "employee_code"
        raise ValidationFailed(field_errors={field: ["Already used by another employee."]}) from exc
    _audit(organization, actor, "employee_created" if creating else "employee_updated", emp)
    if creating:
        emit_event(
            organization=organization,
            event_type="hr.employee_onboarded",
            payload={
                "employee_id": emp.pk,
                "employee_code": emp.employee_code,
                "name": emp.full_name,
                "work_email": emp.work_email,
                "date_of_joining": emp.date_of_joining,
                "employment_type": emp.employment_type,
                "department": emp.department.name if emp.department else None,
                "designation": emp.designation.title if emp.designation else None,
                "manager": (
                    {"name": emp.manager.full_name, "email": emp.manager.work_email}
                    if emp.manager
                    else None
                ),
            },
        )
    return emp


@transaction.atomic
def offboard_employee(
    *, organization: Organization, actor: User, employee_id: Any, exit_date: dt.date
) -> Employee:
    emp = _get(Employee, organization, employee_id, "Employee", lock=True)
    if emp.status == EmployeeStatus.EXITED:
        raise InvalidStateTransition("This employee has already left.")
    if exit_date < emp.date_of_joining:
        raise ValidationFailed(field_errors={"exit_date": ["Can't be before the joining date."]})
    emp.date_of_exit = exit_date
    emp.status = EmployeeStatus.EXITED
    emp.updated_by = actor
    emp.save()
    # Future leave that hasn't started can't be taken any more.
    LeaveRequest.objects.filter(
        employee=emp,
        status__in=[LeaveStatus.PENDING, LeaveStatus.APPROVED],
        start_date__gt=exit_date,
    ).update(status=LeaveStatus.CANCELLED, decision_comment="Employee left")
    _audit(organization, actor, "employee_offboarded", emp, exit_date=exit_date)
    emit_event(
        organization=organization,
        event_type="hr.employee_offboarded",
        payload={"employee_id": emp.pk, "name": emp.full_name, "exit_date": exit_date},
    )
    return emp


def employee_for_user(organization: Organization, user: Any) -> Employee | None:
    return (
        Employee.objects.filter(organization=organization, user=user)
        .exclude(status=EmployeeStatus.EXITED)
        .select_related("manager", "department", "designation")
        .first()
    )


# ------------------------------------------------------------------ leave
@transaction.atomic
def save_leave_type(
    *, organization: Organization, actor: User, data: dict[str, Any], obj: LeaveType | None = None
) -> LeaveType:
    lt = obj or LeaveType(organization=organization, created_by=actor)
    for f in ("name", "annual_allocation", "is_paid", "is_active"):
        if f in data:
            setattr(lt, f, data[f])
    lt.updated_by = actor
    _save(lt, "name", "A leave type with this name already exists.")
    _audit(organization, actor, "leave_type_saved", lt)
    return lt


def leave_year(d: dt.date) -> tuple[dt.date, dt.date]:
    """Leave allowances run per calendar year."""
    return dt.date(d.year, 1, 1), dt.date(d.year, 12, 31)


def leave_taken(
    employee: Employee, leave_type: LeaveType, year: int, *, exclude: Any = None
) -> dict:
    start, end = dt.date(year, 1, 1), dt.date(year, 12, 31)
    qs = LeaveRequest.objects.filter(
        employee=employee, leave_type=leave_type, start_date__gte=start, start_date__lte=end
    )
    if exclude:
        qs = qs.exclude(pk=exclude)
    approved = qs.filter(status=LeaveStatus.APPROVED).aggregate(v=Sum("days"))["v"] or ZERO
    pending = qs.filter(status=LeaveStatus.PENDING).aggregate(v=Sum("days"))["v"] or ZERO
    return {"approved": approved, "pending": pending}


def leave_balances(organization: Organization, employee: Employee, year: int) -> list[dict]:
    out = []
    for lt in LeaveType.objects.filter(organization=organization, is_active=True):
        t = leave_taken(employee, lt, year)
        limited = lt.annual_allocation > 0
        out.append(
            {
                "leave_type": {"id": str(lt.pk), "name": lt.name, "is_paid": lt.is_paid},
                "year": year,
                "allocation": lt.annual_allocation if limited else None,
                "approved": t["approved"],
                "pending": t["pending"],
                "available": (lt.annual_allocation - t["approved"] - t["pending"])
                if limited
                else None,
            }
        )
    return out


def _check_leave(
    organization: Organization,
    emp: Employee,
    lt: LeaveType,
    start: dt.date,
    end: dt.date,
    days: Decimal,
    *,
    exclude: Any = None,
) -> None:
    if end < start:
        raise ValidationFailed(field_errors={"end_date": ["Must be on or after the start date."]})
    if start.year != end.year:
        raise ValidationFailed(
            field_errors={"end_date": ["Split leave that crosses a year end into two requests."]}
        )
    span = Decimal((end - start).days + 1)
    if days <= 0 or days > span or (days * 2) % 1 != 0:
        raise ValidationFailed(
            field_errors={"days": [f"Must be between 0.5 and {span} in half-day steps."]}
        )
    if emp.status == EmployeeStatus.EXITED or (emp.date_of_exit and end > emp.date_of_exit):
        raise ValidationFailed(field_errors={"end_date": ["After the employee's exit date."]})
    if start < emp.date_of_joining:
        raise ValidationFailed(field_errors={"start_date": ["Before the employee's joining date."]})
    clash = (
        LeaveRequest.objects.filter(
            employee=emp,
            status__in=[LeaveStatus.PENDING, LeaveStatus.APPROVED],
            start_date__lte=end,
            end_date__gte=start,
        )
        .exclude(pk=exclude)
        .exists()
    )
    if clash:
        raise LeaveOverlap()
    if lt.annual_allocation > 0:
        t = leave_taken(emp, lt, start.year, exclude=exclude)
        available = lt.annual_allocation - t["approved"] - t["pending"]
        if days > available:
            raise InsufficientLeaveBalance(
                details={"available": str(available), "requested": str(days)}
            )


@transaction.atomic
def request_leave(
    *, organization: Organization, actor: User, employee: Employee, data: dict[str, Any]
) -> LeaveRequest:
    Employee.objects.select_for_update().filter(pk=employee.pk).first()  # serialise per employee
    lt = _same_org(organization, data["leave_type"], "leave_type")
    if not lt.is_active:
        raise ValidationFailed(field_errors={"leave_type": ["This leave type is archived."]})
    start, end = data["start_date"], data["end_date"]
    days = data.get("days") or Decimal((end - start).days + 1)
    days = to_decimal(days)
    _check_leave(organization, employee, lt, start, end, days)
    req = LeaveRequest.objects.create(
        organization=organization,
        employee=employee,
        leave_type=lt,
        start_date=start,
        end_date=end,
        days=days,
        reason=data.get("reason", ""),
        created_by=actor,
        updated_by=actor,
    )
    _audit(organization, actor, "leave_requested", req, days=str(days))
    emit_event(
        organization=organization,
        event_type="hr.leave_requested",
        payload={
            "leave_request_id": req.pk,
            "employee": employee.full_name,
            "leave_type": lt.name,
            "start_date": start,
            "end_date": end,
            "days": days,
            "manager": (
                {"name": employee.manager.full_name, "email": employee.manager.work_email}
                if employee.manager
                else None
            ),
        },
    )
    return req


def can_decide_leave(req: LeaveRequest, user: Any, permissions: frozenset[str]) -> bool:
    if "hr.approve_leave" in permissions:
        return True
    mgr = req.employee.manager
    return bool(mgr and mgr.user_id and mgr.user_id == getattr(user, "pk", None))


@transaction.atomic
def decide_leave(
    *,
    organization: Organization,
    actor: User,
    permissions: frozenset[str],
    request_id: Any,
    approve: bool,
    comment: str = "",
) -> LeaveRequest:
    req = _get(LeaveRequest, organization, request_id, "Leave request", lock=True)
    if not can_decide_leave(req, actor, permissions):
        raise PermissionDenied("Only the employee's manager or HR can decide this request.")
    if req.employee.user_id and req.employee.user_id == actor.pk:
        raise PermissionDenied("You can't decide your own leave request.")
    if req.status != LeaveStatus.PENDING:
        raise InvalidStateTransition(f"This request is already {req.status}.")
    if approve:
        _check_leave(
            organization,
            req.employee,
            req.leave_type,
            req.start_date,
            req.end_date,
            req.days,
            exclude=req.pk,
        )
    req.status = LeaveStatus.APPROVED if approve else LeaveStatus.REJECTED
    req.approver = actor
    req.decided_at = timezone.now()
    req.decision_comment = comment
    req.updated_by = actor
    req.save()
    _audit(organization, actor, "leave_approved" if approve else "leave_rejected", req)
    emit_event(
        organization=organization,
        event_type="hr.leave_decided",
        payload={
            "leave_request_id": req.pk,
            "employee": req.employee.full_name,
            "work_email": req.employee.work_email,
            "decision": req.status,
            "comment": comment,
        },
    )
    return req


@transaction.atomic
def cancel_leave(
    *, organization: Organization, actor: User, permissions: frozenset[str], request_id: Any
) -> LeaveRequest:
    req = _get(LeaveRequest, organization, request_id, "Leave request", lock=True)
    own = bool(req.employee.user_id and req.employee.user_id == actor.pk)
    if not own and not can_decide_leave(req, actor, permissions):
        raise PermissionDenied("Only the employee, their manager or HR can cancel this request.")
    if req.status not in (LeaveStatus.PENDING, LeaveStatus.APPROVED):
        raise InvalidStateTransition(f"This request is already {req.status}.")
    if (
        req.status == LeaveStatus.APPROVED
        and own
        and "hr.approve_leave" not in permissions
        and req.start_date <= ledger._today(organization)
    ):
        raise BusinessRuleViolation(
            "Leave that has started can only be cancelled by HR.", code="leave_started"
        )
    req.status = LeaveStatus.CANCELLED
    req.updated_by = actor
    req.save()
    _audit(organization, actor, "leave_cancelled", req)
    return req


# ------------------------------------------------------------------ salary setup
@transaction.atomic
def save_component(
    *,
    organization: Organization,
    actor: User,
    data: dict[str, Any],
    obj: SalaryComponent | None = None,
) -> SalaryComponent:
    comp = obj or SalaryComponent(organization=organization, created_by=actor)
    for f in ("name", "component_type", "calc_type", "is_active"):
        if f in data:
            setattr(comp, f, data[f])
    if "liability_account" in data:
        acc: Account | None = _same_org(
            organization, data["liability_account"], "liability_account"
        )
        if acc is not None and acc.account_type != AccountType.LIABILITY:
            raise ValidationFailed(
                field_errors={"liability_account": ["Pick a liability account."]}
            )
        comp.liability_account = acc
    if comp.component_type == ComponentType.EARNING:
        comp.liability_account = None
    comp.updated_by = actor
    _save(comp, "name", "A component with this name already exists.")
    _audit(organization, actor, "component_saved", comp)
    return comp


@transaction.atomic
def save_salary_structure(
    *, organization: Organization, actor: User, employee_id: Any, data: dict[str, Any]
) -> SalaryStructure:
    emp = _get(Employee, organization, employee_id, "Employee", lock=True)
    seen = set()
    lines = []
    for i, raw in enumerate(data.get("lines") or []):
        comp: SalaryComponent = _same_org(organization, raw["component"], f"lines[{i}].component")
        if comp.pk in seen:
            raise ValidationFailed(field_errors={f"lines[{i}].component": ["Listed twice."]})
        seen.add(comp.pk)
        amount = to_decimal(raw["amount_or_percent"])
        if amount < 0 or (comp.calc_type == CalcType.PERCENT_OF_BASIC and amount > 100):
            raise ValidationFailed(
                field_errors={f"lines[{i}].amount_or_percent": ["Out of range."]}
            )
        lines.append((comp, amount))
    structure = SalaryStructure(
        organization=organization,
        employee=emp,
        effective_from=data["effective_from"],
        basic_monthly=quantize_money(data["basic_monthly"]),
        created_by=actor,
        updated_by=actor,
    )
    _save(structure, "effective_from", "A structure already starts on this date.")
    SalaryStructureLine.objects.bulk_create(
        [
            SalaryStructureLine(
                organization=organization,
                structure=structure,
                component=c,
                amount_or_percent=a,
                created_by=actor,
                updated_by=actor,
            )
            for c, a in lines
        ]
    )
    # Salary figures are sensitive: the audit row records that it changed, not the amounts.
    _audit(organization, actor, "salary_structure_saved", structure, employee=emp.employee_code)
    return structure


def structure_on(employee: Employee, day: dt.date) -> SalaryStructure | None:
    return (
        SalaryStructure.objects.filter(employee=employee, effective_from__lte=day)
        .prefetch_related("lines__component")
        .order_by("-effective_from")
        .first()
    )


# ------------------------------------------------------------------ payroll
def _validate_period(start: dt.date, end: dt.date) -> None:
    if end < start:
        raise ValidationFailed(field_errors={"period_end": ["Must be on or after the start."]})
    if (start.year, start.month) != (end.year, end.month):
        raise ValidationFailed(
            field_errors={"period_end": ["A payroll run covers one calendar month or part of one."]}
        )


@transaction.atomic
def create_payroll_run(
    *, organization: Organization, actor: User, period_start: dt.date, period_end: dt.date
) -> PayrollRun:
    _validate_period(period_start, period_end)
    clash = PayrollRun.objects.filter(
        organization=organization, period_start__lte=period_end, period_end__gte=period_start
    ).exists()
    if clash:
        raise PayrollOverlap()
    run = PayrollRun(
        organization=organization,
        period_start=period_start,
        period_end=period_end,
        created_by=actor,
        updated_by=actor,
    )
    try:
        with transaction.atomic():
            run.save()
    except IntegrityError as exc:
        raise PayrollOverlap() from exc
    _audit(organization, actor, "payroll_created", run)
    return run


def _unpaid_leave_days(emp: Employee, start: dt.date, end: dt.date) -> Decimal:
    """Approved unpaid leave inside the period, counted pro rata when a request
    spans the period boundary."""
    total = ZERO
    for req in LeaveRequest.objects.filter(
        employee=emp,
        status=LeaveStatus.APPROVED,
        leave_type__is_paid=False,
        start_date__lte=end,
        end_date__gte=start,
    ):
        span = (req.end_date - req.start_date).days + 1
        inside = (min(req.end_date, end) - max(req.start_date, start)).days + 1
        total += (req.days * inside / span).quantize(Decimal("0.01"))
    return total


def compute_payslip(emp: Employee, start: dt.date, end: dt.date) -> dict[str, Any] | None:
    """Pay for one employee and period. Monthly amounts are paid in proportion
    to paid days / days in the month; paid days = employed days in the period
    minus approved unpaid leave. Percent components apply to the prorated basic;
    fixed deductions are taken in full (capped so net pay is never negative)."""
    structure = structure_on(emp, end)
    if structure is None:
        return None
    first = max(start, emp.date_of_joining)
    last = min(end, emp.date_of_exit) if emp.date_of_exit else end
    if last < first:
        return None
    month_days = Decimal(calendar.monthrange(start.year, start.month)[1])
    employed = Decimal((last - first).days + 1)
    unpaid = min(_unpaid_leave_days(emp, first, last), employed)
    paid_days = employed - unpaid
    factor = paid_days / month_days
    basic = quantize_money(structure.basic_monthly * factor)
    earnings = [
        {
            "component": "Basic",
            "type": "earning",
            "calc": "fixed",
            "rate": str(structure.basic_monthly),
            "amount": str(basic),
        }
    ]
    deductions: list[dict[str, Any]] = []
    gross = basic
    for line in structure.lines.all():
        comp = line.component
        if not comp.is_active:
            continue
        if comp.calc_type == CalcType.PERCENT_OF_BASIC:
            amount = quantize_money(basic * line.amount_or_percent / 100)
        elif comp.component_type == ComponentType.EARNING:
            amount = quantize_money(line.amount_or_percent * factor)
        else:
            amount = quantize_money(line.amount_or_percent)
        row: dict[str, Any] = {
            "component_id": str(comp.pk),
            "component": comp.name,
            "type": comp.component_type,
            "calc": comp.calc_type,
            "rate": str(line.amount_or_percent),
            "amount": amount,
            "liability_account_id": str(comp.liability_account_id or ""),
        }
        if comp.component_type == ComponentType.EARNING:
            gross += amount
            earnings.append({**row, "amount": str(amount)})
        else:
            deductions.append(row)
    total_ded = ZERO
    for row in deductions:
        amount = min(row["amount"], gross - total_ded)
        row["amount"] = str(amount)
        total_ded += amount
    return {
        "basic": basic,
        "gross": gross,
        "deductions": total_ded,
        "net": gross - total_ded,
        "paid_days": paid_days,
        "period_days": month_days,
        "breakdown": {
            "structure_effective_from": structure.effective_from.isoformat(),
            "basic_monthly": str(structure.basic_monthly),
            "employed_days": str(employed),
            "unpaid_leave_days": str(unpaid),
            "earnings": earnings,
            "deductions": deductions,
            "employee": {
                "code": emp.employee_code,
                "name": emp.full_name,
                "department": emp.department.name if emp.department else None,
                "designation": emp.designation.title if emp.designation else None,
            },
        },
    }


def _lock_run(organization: Organization, run_id: Any) -> PayrollRun:
    return _get(PayrollRun, organization, run_id, "Payroll run", lock=True)  # type: ignore[no-any-return]


@transaction.atomic
def compute_payroll(*, organization: Organization, actor: User, run_id: Any) -> PayrollRun:
    """(Re)compute payslips for everyone employed during the period. Allowed
    until the run is approved."""
    run = _lock_run(organization, run_id)
    if run.status not in (PayrollStatus.DRAFT, PayrollStatus.COMPUTED):
        raise InvalidStateTransition(f"A {run.status} payroll run can't be recomputed.")
    run.payslips.all().delete()
    employees = (
        Employee.objects.filter(organization=organization, date_of_joining__lte=run.period_end)
        .filter(Q(date_of_exit__isnull=True) | Q(date_of_exit__gte=run.period_start))
        .select_related("department", "designation")
    )
    slips = []
    for emp in employees:
        values = compute_payslip(emp, run.period_start, run.period_end)
        if values is None:
            continue
        slips.append(
            Payslip(
                organization=organization,
                payroll_run=run,
                employee=emp,
                created_by=actor,
                updated_by=actor,
                **values,
            )
        )
    if not slips:
        raise NothingToPay()
    Payslip.objects.bulk_create(slips)
    run.total_gross = sum((s.gross for s in slips), ZERO)
    run.total_deductions = sum((s.deductions for s in slips), ZERO)
    run.total_net = run.total_gross - run.total_deductions
    run.status = PayrollStatus.COMPUTED
    run.computed_at = timezone.now()
    run.updated_by = actor
    run.save()
    _audit(organization, actor, "payroll_computed", run, payslips=len(slips))
    return run


@transaction.atomic
def approve_payroll(*, organization: Organization, actor: User, run_id: Any) -> PayrollRun:
    run = _lock_run(organization, run_id)
    if run.status != PayrollStatus.COMPUTED:
        raise InvalidStateTransition(
            f"Only computed runs can be approved (this one is {run.status})."
        )
    run.status = PayrollStatus.APPROVED
    run.approved_by = actor
    run.approved_at = timezone.now()
    run.updated_by = actor
    run.save()
    _audit(organization, actor, "payroll_approved", run)
    return run


@transaction.atomic
def reopen_payroll(*, organization: Organization, actor: User, run_id: Any) -> PayrollRun:
    """Send an approved (not yet posted) run back for changes."""
    run = _lock_run(organization, run_id)
    if run.status != PayrollStatus.APPROVED:
        raise InvalidStateTransition("Only approved, unposted runs can be reopened.")
    run.status = PayrollStatus.COMPUTED
    run.approved_by = None
    run.approved_at = None
    run.updated_by = actor
    run.save()
    _audit(organization, actor, "payroll_reopened", run)
    return run


def payroll_entry_lines(organization: Organization, run: PayrollRun) -> list[Any]:
    """Dr Salaries Expense (gross) / Cr Salaries Payable (net) / Cr deduction liabilities."""
    expense = ledger.posting_account(organization, "salaries_expense")
    payable = ledger.posting_account(organization, "salaries_payable")
    by_account: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for slip in run.payslips.all():
        for row in slip.breakdown.get("deductions", []):
            key = row.get("liability_account_id") or ""
            by_account[key] += to_decimal(row["amount"])
    period = f"{run.period_start:%Y-%m-%d} to {run.period_end:%Y-%m-%d}"
    lines = [
        ledger.debit(expense, run.total_gross, f"Gross salaries {period}"),
        ledger.credit(payable, run.total_net, f"Net salaries payable {period}"),
    ]
    default_liability: Account | None = None
    for key, amount in sorted(by_account.items()):
        if not amount:
            continue
        if key:
            acc = Account.objects.get(organization=organization, pk=key)
        else:
            default_liability = default_liability or ledger.posting_account(
                organization, "deductions_payable"
            )
            acc = default_liability
        lines.append(ledger.credit(acc, amount, f"Payroll deductions {period}"))
    return lines


@transaction.atomic
def post_payroll(*, organization: Organization, actor: User, run_id: Any) -> PayrollRun:
    run = _lock_run(organization, run_id)
    if run.status != PayrollStatus.APPROVED:
        if run.status == PayrollStatus.POSTED:
            raise BusinessRuleViolation(
                "This payroll run is already posted.", code="already_posted"
            )
        raise InvalidStateTransition(
            f"Only approved runs can be posted (this one is {run.status})."
        )
    entry = ledger.post_journal_entry(
        organization=organization,
        actor=actor,
        journal_code="PAY",
        entry_date=run.period_end,
        lines=payroll_entry_lines(organization, run),
        memo=str(run),
        source_type="payroll_run",
        source_id=run.pk,
    )
    run.journal_entry = entry
    run.status = PayrollStatus.POSTED
    run.posted_at = timezone.now()
    run.updated_by = actor
    run.save()
    _audit(organization, actor, "payroll_posted", run, entry=entry.number)
    emit_event(
        organization=organization,
        event_type="hr.payroll_posted",
        payload={
            "payroll_run_id": run.pk,
            "period_start": run.period_start,
            "period_end": run.period_end,
            "employees": run.payslips.count(),
            "total_net": run.total_net,
        },
    )
    return run


@transaction.atomic
def pay_payroll(
    *,
    organization: Organization,
    actor: User,
    run_id: Any,
    payment_method: PaymentMethod,
    payment_date: dt.date | None = None,
) -> PayrollRun:
    """Pay all net salaries of a posted run: Dr Salaries Payable / Cr bank or cash."""
    run = _lock_run(organization, run_id)
    _same_org(organization, payment_method, "payment_method")
    if run.status != PayrollStatus.POSTED:
        raise InvalidStateTransition("Post the payroll run before paying it.")
    if run.paid_at:
        raise BusinessRuleViolation("These salaries are already paid.", code="already_paid")
    if not payment_method.is_active:
        raise ValidationFailed(field_errors={"payment_method": ["This method is archived."]})
    day = payment_date or ledger._today(organization)
    if day < run.period_start:
        raise ValidationFailed(field_errors={"payment_date": ["Before the payroll period."]})
    payable = ledger.posting_account(organization, "salaries_payable")
    entry = ledger.post_journal_entry(
        organization=organization,
        actor=actor,
        journal_code="BNK",
        entry_date=day,
        lines=[
            ledger.debit(payable, run.total_net, f"Salaries paid {run.period_start:%Y-%m}"),
            ledger.credit(payment_method.default_account, run.total_net, payment_method.name),
        ],
        memo=f"Salary payment, {run}",
        source_type="payroll_payment",
        source_id=run.pk,
    )
    PayrollRun.objects.filter(pk=run.pk).update(
        paid_at=timezone.now(),
        payment_date=day,
        payment_method=payment_method,
        payment_entry=entry,
        updated_by=actor,
    )
    run.refresh_from_db()
    _audit(organization, actor, "payroll_paid", run, entry=entry.number)
    return run


@transaction.atomic
def delete_payroll_run(*, organization: Organization, actor: User, run_id: Any) -> None:
    run = _lock_run(organization, run_id)
    if run.status not in (PayrollStatus.DRAFT, PayrollStatus.COMPUTED):
        raise InvalidStateTransition("Only draft or computed runs can be deleted.")
    _audit(organization, actor, "payroll_deleted", run)
    run.delete()
