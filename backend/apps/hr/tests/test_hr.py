"""HR & payroll: employees, leave with balances and approvals, salary privacy,
payroll compute -> approve -> post -> pay, and payslip immutability."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest
from django.db import DatabaseError, transaction

from apps.audit.models import AuditLog
from apps.automation.models import OutboxEvent
from apps.finance.models import Account
from apps.finance.services import ensure_fiscal_year
from apps.hr.models import Employee, PayrollRun, Payslip, PayslipImmutable
from tests.factories import OrganizationFactory
from tests.flows import balance, ledger_lines, payment_method, trial_balance_ok

D = Decimal
pytestmark = pytest.mark.django_db
HR = "/api/v1/hr"


def _month(offset: int = 1) -> tuple[dt.date, dt.date]:
    """A full calendar month ``offset`` months before the current one."""
    d = dt.date.today().replace(day=1)
    for _ in range(offset):
        d = (d - dt.timedelta(days=1)).replace(day=1)
    nxt = (d + dt.timedelta(days=32)).replace(day=1)
    return d, nxt - dt.timedelta(days=1)


@pytest.fixture
def org():
    o = OrganizationFactory()
    start, _ = _month(2)
    ensure_fiscal_year(o, start)
    ensure_fiscal_year(o, dt.date.today())
    return o


@pytest.fixture
def owner(org, make_member):
    return make_member(org, owner=True)


@pytest.fixture
def client(org, owner, auth_client):
    return auth_client(owner, org)


def _employee(client, **kw):
    body = {
        "first_name": "Ayesha",
        "last_name": "Khan",
        "date_of_joining": "2024-01-01",
        "status": "active",
        **kw,
    }
    r = client.post(f"{HR}/employees/", body, format="json")
    assert r.status_code == 201, r.data
    return r.data


# ------------------------------------------------------------------ employees
def test_create_employee_assigns_code_emits_event_and_audits(client, org):
    dept = client.post(f"{HR}/departments/", {"name": "Sales"}, format="json").data
    des = client.post(f"{HR}/designations/", {"title": "Sales Executive"}, format="json").data
    emp = _employee(
        client,
        department=dept["id"],
        designation=des["id"],
        status="onboarding",
        work_email="ayesha@example.test",
    )
    assert emp["employee_code"].startswith("EMP-")
    assert emp["department_name"] == "Sales" and emp["designation_title"] == "Sales Executive"
    assert "basic_monthly" not in emp and "salary" not in str(emp).lower()
    ev = OutboxEvent.objects.get(organization=org, event_type="hr.employee_onboarded")
    assert ev.payload["name"] == "Ayesha Khan" and ev.payload["department"] == "Sales"
    assert AuditLog.objects.filter(organization=org, action="hr.employee_created").exists()
    # department now counts the employee and can't be deleted
    assert client.get(f"{HR}/departments/{dept['id']}/").data["employee_count"] == 1
    r = client.delete(f"{HR}/departments/{dept['id']}/")
    assert r.status_code == 409 and r.data["error"]["code"] == "in_use"


def test_linked_user_must_be_member_and_unique(client, org, make_member):
    from tests.factories import UserFactory

    stranger = UserFactory()
    r = client.post(
        f"{HR}/employees/",
        {"first_name": "X", "date_of_joining": "2024-01-01", "user": str(stranger.pk)},
        format="json",
    )
    assert r.status_code == 400 and "user" in r.data["error"]["field_errors"]
    member = make_member(org)
    _employee(client, user=str(member.pk))
    r = client.post(
        f"{HR}/employees/",
        {"first_name": "Y", "date_of_joining": "2024-01-01", "user": str(member.pk)},
        format="json",
    )
    assert r.status_code == 400 and "user" in r.data["error"]["field_errors"]


def test_offboard_cancels_future_leave_and_locks_record(client, org):
    emp = _employee(client)
    lt = client.post(
        f"{HR}/leave-types/", {"name": "Annual", "annual_allocation": "20"}, format="json"
    ).data
    future = dt.date.today() + dt.timedelta(days=40)
    r = client.post(
        f"{HR}/leave-requests/",
        {
            "employee": emp["id"],
            "leave_type": lt["id"],
            "start_date": str(future),
            "end_date": str(future),
        },
        format="json",
    )
    assert r.status_code == 201, r.data
    r = client.post(
        f"{HR}/employees/{emp['id']}/offboard/", {"exit_date": str(dt.date.today())}, format="json"
    )
    assert r.status_code == 200 and r.data["status"] == "exited"
    assert client.get(f"{HR}/leave-requests/").data["results"][0]["status"] == "cancelled"
    r = client.patch(f"{HR}/employees/{emp['id']}/", {"phone": "1"}, format="json")
    assert r.status_code == 409
    assert client.get(f"{HR}/employees/").data["count"] == 0  # current staff only
    assert client.get(f"{HR}/employees/?status=all").data["count"] == 1


# ------------------------------------------------------------------ leave
@pytest.fixture
def team(org, client, make_member, auth_client):
    """A manager (plain member, no HR permissions) and their report, both with logins."""
    mgr_user = make_member(org)
    staff_user = make_member(org)
    mgr = _employee(client, first_name="Manager", user=str(mgr_user.pk))
    staff = _employee(client, first_name="Staff", user=str(staff_user.pk), manager=mgr["id"])
    annual = client.post(
        f"{HR}/leave-types/", {"name": "Annual", "annual_allocation": "5"}, format="json"
    ).data
    unpaid = client.post(
        f"{HR}/leave-types/",
        {"name": "Unpaid", "annual_allocation": "0", "is_paid": False},
        format="json",
    ).data
    return {
        "mgr": auth_client(mgr_user, org),
        "staff": auth_client(staff_user, org),
        "staff_emp": staff,
        "annual": annual,
        "unpaid": unpaid,
    }


def _days_from_now(n):
    return str(dt.date.today() + dt.timedelta(days=n))


def test_self_service_leave_flow_with_manager_approval(team, org, client):
    staff, mgr = team["staff"], team["mgr"]
    r = staff.post(
        f"{HR}/me/leave-requests/",
        {
            "leave_type": team["annual"]["id"],
            "start_date": _days_from_now(10),
            "end_date": _days_from_now(12),
        },
        format="json",
    )
    assert r.status_code == 201, r.data
    assert r.data["days"] == "3.00"
    req = r.data
    bal = {b["leave_type"]["name"]: b for b in staff.get(f"{HR}/me/leave-balances/").data}
    assert bal["Annual"]["pending"] == D("3") and bal["Annual"]["available"] == D("2")
    assert bal["Unpaid"]["available"] is None  # no limit
    # overlap and insufficient balance
    r = staff.post(
        f"{HR}/me/leave-requests/",
        {
            "leave_type": team["unpaid"]["id"],
            "start_date": _days_from_now(12),
            "end_date": _days_from_now(12),
        },
        format="json",
    )
    assert r.status_code == 409 and r.data["error"]["code"] == "leave_overlap"
    r = staff.post(
        f"{HR}/me/leave-requests/",
        {
            "leave_type": team["annual"]["id"],
            "start_date": _days_from_now(20),
            "end_date": _days_from_now(22),
        },
        format="json",
    )
    assert r.status_code == 409 and r.data["error"]["code"] == "insufficient_leave_balance"
    # the employee can't approve their own request; the manager can
    r = staff.post(f"{HR}/leave-requests/{req['id']}/approve/", {}, format="json")
    assert r.status_code == 403
    assert mgr.get(f"{HR}/leave-requests/").data["count"] == 1  # sees the report's request
    r = mgr.post(f"{HR}/leave-requests/{req['id']}/approve/", {"comment": "Enjoy"}, format="json")
    assert r.status_code == 200 and r.data["status"] == "approved"
    assert OutboxEvent.objects.filter(organization=org, event_type="hr.leave_decided").exists()
    # a rejection needs no balance; cancelling restores the balance
    r = staff.post(f"{HR}/leave-requests/{req['id']}/cancel/")
    assert r.status_code == 200 and r.data["status"] == "cancelled"
    bal = {b["leave_type"]["name"]: b for b in staff.get(f"{HR}/me/leave-balances/").data}
    assert bal["Annual"]["available"] == D("5")


def test_unrelated_member_cannot_see_or_decide_leave(team, org, make_member, auth_client):
    r = team["staff"].post(
        f"{HR}/me/leave-requests/",
        {
            "leave_type": team["annual"]["id"],
            "start_date": _days_from_now(3),
            "end_date": _days_from_now(3),
        },
        format="json",
    )
    other = auth_client(make_member(org), org)
    assert other.get(f"{HR}/leave-requests/").status_code == 403  # no employee profile
    assert other.post(f"{HR}/leave-requests/{r.data['id']}/approve/").status_code == 403
    assert other.get(f"{HR}/me/payslips/").status_code == 404


def test_leave_days_validation(team):
    r = team["staff"].post(
        f"{HR}/me/leave-requests/",
        {
            "leave_type": team["annual"]["id"],
            "start_date": _days_from_now(3),
            "end_date": _days_from_now(3),
            "days": "1.5",
        },
        format="json",
    )
    assert r.status_code == 400 and "days" in r.data["error"]["field_errors"]
    r = team["staff"].post(
        f"{HR}/me/leave-requests/",
        {
            "leave_type": team["annual"]["id"],
            "start_date": _days_from_now(3),
            "end_date": _days_from_now(4),
            "days": "1.5",
        },
        format="json",
    )
    assert r.status_code == 201 and r.data["days"] == "1.50"  # half day allowed


# ------------------------------------------------------------------ payroll
@pytest.fixture
def payroll(org, client):
    tax_acc = Account.objects.create(
        organization=org, code="2300", name="Income tax withheld", account_type="liability"
    )
    allowance = client.post(
        f"{HR}/salary-components/",
        {"name": "House allowance", "component_type": "earning", "calc_type": "fixed"},
        format="json",
    ).data
    tax = client.post(
        f"{HR}/salary-components/",
        {
            "name": "Income tax",
            "component_type": "deduction",
            "calc_type": "percent_of_basic",
            "liability_account": str(tax_acc.pk),
        },
        format="json",
    ).data
    pension = client.post(
        f"{HR}/salary-components/",
        {"name": "Pension", "component_type": "deduction", "calc_type": "fixed"},
        format="json",
    ).data
    start, end = _month(1)
    a = _employee(client, first_name="Ali", date_of_joining="2023-05-01")
    b = _employee(client, first_name="Bina", date_of_joining=str(start + dt.timedelta(days=15)))
    r = client.post(
        f"{HR}/employees/{a['id']}/salary-structures/",
        {
            "effective_from": "2023-05-01",
            "basic_monthly": "100000",
            "lines": [
                {"component": allowance["id"], "amount_or_percent": "20000"},
                {"component": tax["id"], "amount_or_percent": "10"},
                {"component": pension["id"], "amount_or_percent": "5000"},
            ],
        },
        format="json",
    )
    assert r.status_code == 201, r.data
    r = client.post(
        f"{HR}/employees/{b['id']}/salary-structures/",
        {"effective_from": str(start), "basic_monthly": "60000"},
        format="json",
    )
    assert r.status_code == 201, r.data
    return {"start": start, "end": end, "a": a, "b": b, "tax_acc": tax_acc}


def _run(client, p):
    r = client.post(
        f"{HR}/payroll-runs/",
        {"period_start": str(p["start"]), "period_end": str(p["end"])},
        format="json",
    )
    assert r.status_code == 201, r.data
    return r.data


def test_payroll_compute_approve_post_pay(client, org, payroll):
    run = _run(client, payroll)
    r = client.post(f"{HR}/payroll-runs/{run['id']}/approve/")
    assert r.status_code == 409  # must compute first
    r = client.post(f"{HR}/payroll-runs/{run['id']}/compute/")
    assert r.status_code == 200, r.data
    month_days = (payroll["end"] - payroll["start"]).days + 1
    b_days = month_days - 15
    b_basic = (D(60000) * b_days / month_days).quantize(D("0.01"))
    assert r.data["status"] == "computed" and r.data["employee_count"] == 2
    assert D(r.data["total_gross"]) == D("120000") + b_basic
    assert D(r.data["total_deductions"]) == D("15000")
    assert D(r.data["total_net"]) == D("105000") + b_basic
    slips = {
        s["employee"]["name"]: s
        for s in client.get(f"{HR}/payslips/?payroll_run={run['id']}").data["results"]
    }
    ali = slips["Ali Khan"]
    assert (D(ali["gross"]), D(ali["deductions"]), D(ali["net"])) == (
        D(120000),
        D(15000),
        D(105000),
    )
    assert {d["component"]: d["amount"] for d in ali["breakdown"]["deductions"]} == {
        "Income tax": "10000.00",
        "Pension": "5000.00",
    }
    assert D(slips["Bina Khan"]["paid_days"]) == b_days

    assert client.post(f"{HR}/payroll-runs/{run['id']}/post/").status_code == 409  # not approved
    assert client.post(f"{HR}/payroll-runs/{run['id']}/approve/").status_code == 200
    r = client.post(f"{HR}/payroll-runs/{run['id']}/post/")
    assert r.status_code == 200 and r.data["status"] == "posted", r.data
    lines = ledger_lines(r.data["journal_entry"]["id"])
    gross = D("120000") + b_basic
    assert lines["6000"] == (gross, D(0))  # Dr salaries expense
    assert lines["2100"] == (D(0), D("105000") + b_basic)  # Cr salaries payable (net)
    assert lines["2300"] == (D(0), D("10000"))  # Cr tax withheld
    assert lines["2150"] == (D(0), D("5000"))  # Cr default deductions payable
    assert trial_balance_ok(org)
    assert OutboxEvent.objects.filter(organization=org, event_type="hr.payroll_posted").exists()

    # pay the net salaries
    bank = payment_method(org)
    r = client.post(
        f"{HR}/payroll-runs/{run['id']}/pay/",
        {"payment_method": str(bank.pk), "payment_date": str(payroll["end"])},
        format="json",
    )
    assert r.status_code == 200, r.data
    assert balance(org, "salaries_payable") == 0
    assert (
        client.post(
            f"{HR}/payroll-runs/{run['id']}/pay/", {"payment_method": str(bank.pk)}, format="json"
        ).status_code
        == 409
    )
    assert trial_balance_ok(org)


def test_posted_payslips_are_immutable(client, org, payroll):
    run = _run(client, payroll)
    for step in ("compute", "approve", "post"):
        assert client.post(f"{HR}/payroll-runs/{run['id']}/{step}/").status_code == 200
    slip = Payslip.objects.filter(payroll_run_id=run["id"]).first()
    slip.net = D(1)
    with pytest.raises(PayslipImmutable):
        slip.save()
    with pytest.raises(DatabaseError), transaction.atomic():  # the database refuses too
        Payslip.objects.filter(pk=slip.pk).update(gross=D(1), net=D(1))
    with pytest.raises(DatabaseError), transaction.atomic():
        PayrollRun.objects.filter(pk=run["id"]).update(status="draft")
    assert client.post(f"{HR}/payroll-runs/{run['id']}/compute/").status_code == 409
    assert client.delete(f"{HR}/payroll-runs/{run['id']}/").status_code == 409


def test_unpaid_leave_reduces_paid_days(client, org, payroll):
    unpaid = client.post(
        f"{HR}/leave-types/", {"name": "Unpaid", "is_paid": False}, format="json"
    ).data
    d1 = payroll["start"] + dt.timedelta(days=4)
    r = client.post(
        f"{HR}/leave-requests/",
        {
            "employee": payroll["a"]["id"],
            "leave_type": unpaid["id"],
            "start_date": str(d1),
            "end_date": str(d1 + dt.timedelta(days=2)),
        },
        format="json",
    )
    assert r.status_code == 201, r.data
    assert client.post(f"{HR}/leave-requests/{r.data['id']}/approve/").status_code == 200
    run = _run(client, payroll)
    client.post(f"{HR}/payroll-runs/{run['id']}/compute/")
    slip = Payslip.objects.get(payroll_run_id=run["id"], employee_id=payroll["a"]["id"])
    month_days = (payroll["end"] - payroll["start"]).days + 1
    assert slip.paid_days == month_days - 3
    assert slip.basic == (D(100000) * (month_days - 3) / month_days).quantize(D("0.01"))


def test_overlapping_runs_and_multi_month_periods_rejected(client, payroll):
    _run(client, payroll)
    r = client.post(
        f"{HR}/payroll-runs/",
        {
            "period_start": str(payroll["start"]),
            "period_end": str(payroll["start"] + dt.timedelta(days=5)),
        },
        format="json",
    )
    assert r.status_code == 409 and r.data["error"]["code"] == "payroll_overlap"
    r = client.post(
        f"{HR}/payroll-runs/",
        {
            "period_start": str(payroll["end"]),
            "period_end": str(payroll["end"] + dt.timedelta(days=3)),
        },
        format="json",
    )
    assert r.status_code in (400, 409)


def test_salary_endpoints_need_view_salary(client, org, payroll, make_member, auth_client):
    """HR-07 / exit criterion: no salary data without hr.view_salary."""
    viewer = auth_client(make_member(org, roles=["Viewer"]), org)
    run = _run(client, payroll)
    emp = payroll["a"]["id"]
    assert viewer.get(f"{HR}/employees/").status_code == 200  # can see staff
    for url in (
        f"{HR}/employees/{emp}/salary-structures/",
        f"{HR}/payroll-runs/",
        f"{HR}/payroll-runs/{run['id']}/",
        f"{HR}/payslips/",
        f"{HR}/salary-components/",
    ):
        assert viewer.get(url).status_code == 403, url
    admin = auth_client(make_member(org, roles=["Admin"]), org)
    assert admin.get(f"{HR}/payslips/").status_code == 403  # admins don't see pay either
    hr = auth_client(make_member(org, roles=["HR Manager"]), org)
    assert hr.get(f"{HR}/payslips/").status_code == 200


def test_approval_needs_approve_payroll(client, org, payroll, make_member, auth_client):
    from apps.organizations.models import Membership, Permission, Role

    role = Role.objects.create(organization=org, name="Payroll clerk")
    role.permissions.set(
        Permission.objects.filter(code__in=["hr.manage_payroll", "hr.view_salary"])
    )
    clerk_user = make_member(org)
    Membership.objects.get(user=clerk_user, organization=org).roles.add(role)
    clerk = auth_client(clerk_user, org)
    run = _run(clerk, payroll)
    assert clerk.post(f"{HR}/payroll-runs/{run['id']}/compute/").status_code == 200
    assert clerk.post(f"{HR}/payroll-runs/{run['id']}/approve/").status_code == 403
    assert client.post(f"{HR}/payroll-runs/{run['id']}/approve/").status_code == 200
    assert client.post(f"{HR}/payroll-runs/{run['id']}/reopen/").status_code == 200


def test_employees_see_only_their_own_posted_payslips(
    client, org, payroll, make_member, auth_client
):
    u = make_member(org)
    Employee.objects.filter(pk=payroll["a"]["id"]).update(user=u)
    me = auth_client(u, org)
    run = _run(client, payroll)
    client.post(f"{HR}/payroll-runs/{run['id']}/compute/")
    assert me.get(f"{HR}/me/payslips/").data == []  # not posted yet
    client.post(f"{HR}/payroll-runs/{run['id']}/approve/")
    client.post(f"{HR}/payroll-runs/{run['id']}/post/")
    mine = me.get(f"{HR}/me/payslips/").data
    assert len(mine) == 1 and mine[0]["employee"]["name"] == "Ali Khan"
    other = Payslip.objects.get(payroll_run_id=run["id"], employee_id=payroll["b"]["id"])
    assert me.get(f"{HR}/me/payslips/{other.pk}/").status_code == 404
    assert me.get(f"{HR}/me/payslips/{mine[0]['id']}/").status_code == 200
    assert me.get(f"{HR}/me/").data["employee_code"] == payroll["a"]["employee_code"]


def test_no_structure_means_nothing_to_pay(client, org):
    _employee(client)
    start, end = _month(1)
    r = client.post(
        f"{HR}/payroll-runs/", {"period_start": str(start), "period_end": str(end)}, format="json"
    )
    r = client.post(f"{HR}/payroll-runs/{r.data['id']}/compute/")
    assert r.status_code == 409 and r.data["error"]["code"] == "payroll_empty"


def test_other_org_cannot_be_used_in_hr_payloads(client, org):
    other = OrganizationFactory()
    from apps.hr.models import Department

    foreign = Department.objects.create(organization=other, name="Theirs")
    r = client.post(
        f"{HR}/employees/",
        {"first_name": "Z", "date_of_joining": "2024-01-01", "department": str(foreign.pk)},
        format="json",
    )
    assert r.status_code == 400 and "department" in r.data["error"]["field_errors"]
