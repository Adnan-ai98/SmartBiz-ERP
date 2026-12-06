"""Projects (PRJ-01..05): visibility, membership, Kanban moves, time entries."""

from __future__ import annotations

import datetime as dt
import threading
from decimal import Decimal

import pytest
from django.db import connection

from apps.audit.models import AuditLog
from apps.organizations.services import local_today
from apps.projects import services
from apps.projects.models import Project, Task, TimeEntry
from tests.factories import OrganizationFactory

D = Decimal
pytestmark = pytest.mark.django_db
BASE = "/api/v1/projects"


@pytest.fixture
def org():
    return OrganizationFactory()


@pytest.fixture
def boss(org, make_member):
    return make_member(org, roles=["Project Manager"])


@pytest.fixture
def pm(org, boss, auth_client):
    return auth_client(boss, org)


@pytest.fixture
def staff(org, make_member):
    return make_member(org, roles=["Employee"])


@pytest.fixture
def emp(org, staff, auth_client):
    return auth_client(staff, org)


def _project(client, **extra):
    r = client.post(
        f"{BASE}/projects/", {"name": "Website", "budget": "50000", **extra}, format="json"
    )
    assert r.status_code == 201, r.data
    return r.data


def _task(client, project, **extra):
    r = client.post(
        f"{BASE}/projects/{project['id']}/tasks/", {"title": "Design", **extra}, format="json"
    )
    assert r.status_code == 201, r.data
    return r.data


def test_create_project_with_code_customer_and_manager(org, pm, boss):
    customer = pm.post("/api/v1/crm/customers/", {"name": "Acme"}, format="json")
    # The project manager role can only view customers, so create one directly when needed.
    if customer.status_code != 201:
        from apps.crm.models import Customer

        cust_id = str(Customer.objects.create(organization=org, name="Acme", code="C-1").pk)
    else:
        cust_id = customer.data["id"]
    p = _project(pm, customer=cust_id, start_date="2026-01-01", end_date="2026-06-30")
    assert p["code"].startswith("PRJ-") and p["manager"]["id"] == str(boss.pk)
    assert p["customer"]["id"] == cust_id and D(p["budget"]) == D("50000.00")
    assert p["is_member"] and p["can_edit_tasks"]
    assert p["summary"] == {"tasks_by_status": {}, "tasks_total": 0, "hours_logged": "0"}
    assert AuditLog.objects.filter(organization=org, action="projects.project_created").exists()


def test_project_validation(pm):
    r = pm.post(
        f"{BASE}/projects/",
        {"name": "X", "start_date": "2026-05-01", "end_date": "2026-04-01"},
        format="json",
    )
    assert r.status_code == 400 and "end_date" in r.data["error"]["field_errors"]
    assert (
        pm.post(f"{BASE}/projects/", {"name": "X", "budget": "-1"}, format="json").status_code
        == 400
    )
    _project(pm, code="WEB")
    r = pm.post(f"{BASE}/projects/", {"name": "Y", "code": "WEB"}, format="json")
    assert r.status_code == 400 and "code" in r.data["error"]["field_errors"]


def test_private_projects_are_invisible_to_non_members(org, pm, emp, staff):
    public = _project(pm, name="Public")
    private = _project(pm, name="Secret", visibility="members")
    ids = {p["id"] for p in emp.get(f"{BASE}/projects/").data["results"]}
    assert public["id"] in ids and private["id"] not in ids
    assert emp.get(f"{BASE}/projects/{private['id']}/").status_code == 404
    assert emp.get(f"{BASE}/projects/{private['id']}/tasks/").status_code == 404
    # Add the employee: now they see it.
    r = pm.post(f"{BASE}/projects/{private['id']}/members/", {"user": str(staff.pk)}, format="json")
    assert r.status_code == 201
    assert emp.get(f"{BASE}/projects/{private['id']}/").status_code == 200
    members = pm.get(f"{BASE}/projects/{private['id']}/members/").data
    assert {m["role"] for m in members} == {"manager", "member"}
    assert pm.delete(f"{BASE}/projects/{private['id']}/members/?user={staff.pk}").status_code == 204
    assert emp.get(f"{BASE}/projects/{private['id']}/").status_code == 404


def test_member_management_rules(org, pm, emp, boss, staff, make_member):
    p = _project(pm)
    assert (
        emp.post(
            f"{BASE}/projects/{p['id']}/members/", {"user": str(staff.pk)}, format="json"
        ).status_code
        == 403
    )
    r = pm.delete(f"{BASE}/projects/{p['id']}/members/?user={boss.pk}")
    assert r.status_code == 409 and r.data["error"]["code"] == "manager_member"
    outsider = make_member(OrganizationFactory())
    r = pm.post(f"{BASE}/projects/{p['id']}/members/", {"user": str(outsider.pk)}, format="json")
    assert r.status_code == 400
    assert pm.delete(f"{BASE}/projects/{p['id']}/members/?user={staff.pk}").status_code == 404


def test_only_members_change_tasks(pm, emp, staff):
    p = _project(pm)
    r = emp.post(f"{BASE}/projects/{p['id']}/tasks/", {"title": "x"}, format="json")
    assert r.status_code == 403  # can see the project, isn't a member
    pm.post(f"{BASE}/projects/{p['id']}/members/", {"user": str(staff.pk)}, format="json")
    t = _task(emp, p, assignee=str(staff.pk), priority="high")
    assert t["assignee"]["id"] == str(staff.pk) and t["priority"] == "high"
    r = emp.patch(f"{BASE}/tasks/{t['id']}/", {"title": "Design v2"}, format="json")
    assert r.status_code == 200 and r.data["title"] == "Design v2"
    mine = emp.get(f"{BASE}/tasks/", {"assignee": "me"}).data["results"]
    assert [x["id"] for x in mine] == [t["id"]]


def test_private_project_assignee_must_be_member(pm, staff):
    p = _project(pm, visibility="members")
    r = pm.post(
        f"{BASE}/projects/{p['id']}/tasks/",
        {"title": "x", "assignee": str(staff.pk)},
        format="json",
    )
    assert r.status_code == 400 and "assignee" in r.data["error"]["field_errors"]


def test_kanban_move_renumbers_columns(pm):
    p = _project(pm)
    a, b, c = (_task(pm, p, title=t) for t in "ABC")
    assert [a["position"], b["position"], c["position"]] == [0, 1, 2]
    r = pm.post(f"{BASE}/tasks/{c['id']}/move/", {"status": "todo", "position": 0}, format="json")
    assert r.status_code == 200
    board = pm.get(f"{BASE}/projects/{p['id']}/tasks/").data
    assert [t["title"] for t in board if t["status"] == "todo"] == ["C", "A", "B"]
    r = pm.post(f"{BASE}/tasks/{a['id']}/move/", {"status": "done", "position": 5}, format="json")
    assert r.data["status"] == "done" and r.data["position"] == 0 and r.data["completed_at"]
    board = pm.get(f"{BASE}/projects/{p['id']}/tasks/").data
    todo = [(t["title"], t["position"]) for t in board if t["status"] == "todo"]
    assert todo == [("C", 0), ("B", 1)]
    r = pm.post(f"{BASE}/tasks/{a['id']}/move/", {"status": "review"}, format="json")
    assert r.data["completed_at"] is None
    detail = pm.get(f"{BASE}/projects/{p['id']}/").data
    assert detail["summary"]["tasks_by_status"] == {"todo": 2, "review": 1}


def test_status_change_through_update_moves_to_column_end(pm):
    p = _project(pm)
    _task(pm, p, title="A", status="done")
    b = _task(pm, p, title="B")
    r = pm.patch(f"{BASE}/tasks/{b['id']}/", {"title": "B", "status": "done"}, format="json")
    assert r.status_code == 200 and (r.data["status"], r.data["position"]) == ("done", 1)


def test_closed_project_freezes_tasks(pm):
    p = _project(pm)
    t = _task(pm, p)
    pm.patch(f"{BASE}/projects/{p['id']}/", {"status": "completed"}, format="json")
    r = pm.post(f"{BASE}/tasks/{t['id']}/move/", {"status": "done"}, format="json")
    assert r.status_code == 409 and r.data["error"]["code"] == "project_closed"


def test_subtask_must_belong_to_same_project(pm):
    p1, p2 = _project(pm, name="One"), _project(pm, name="Two")
    parent = _task(pm, p1)
    r = pm.post(
        f"{BASE}/projects/{p2['id']}/tasks/",
        {"title": "x", "parent_task": parent["id"]},
        format="json",
    )
    assert r.status_code == 400
    child = _task(pm, p1, parent_task=parent["id"])
    assert str(child["parent_task"]) == parent["id"]


def test_time_entries(org, pm, emp, staff, boss):
    p = _project(pm)
    t = _task(pm, p)
    today = str(local_today(org))
    # Not a member yet.
    assert (
        emp.post(
            f"{BASE}/time-entries/",
            {"task": t["id"], "work_date": today, "hours": "2"},
            format="json",
        ).status_code
        == 403
    )
    pm.post(f"{BASE}/projects/{p['id']}/members/", {"user": str(staff.pk)}, format="json")
    r = emp.post(
        f"{BASE}/time-entries/",
        {"task": t["id"], "work_date": today, "hours": "7.5", "note": "x"},
        format="json",
    )
    assert r.status_code == 201, r.data
    entry = r.data
    r = emp.post(
        f"{BASE}/time-entries/", {"task": t["id"], "work_date": today, "hours": "17"}, format="json"
    )
    assert r.status_code == 400  # 24 h a day
    tomorrow = str(local_today(org) + dt.timedelta(days=1))
    r = emp.post(
        f"{BASE}/time-entries/",
        {"task": t["id"], "work_date": tomorrow, "hours": "1"},
        format="json",
    )
    assert r.status_code == 400
    pm.post(
        f"{BASE}/time-entries/", {"task": t["id"], "work_date": today, "hours": "1"}, format="json"
    )
    # Employees see only their own time; the project manager sees everyone's.
    assert {e["user"]["id"] for e in emp.get(f"{BASE}/time-entries/").data["results"]} == {
        str(staff.pk)
    }
    assert len(pm.get(f"{BASE}/time-entries/", {"project": p["id"]}).data["results"]) == 2
    # Nobody edits someone else's time.
    assert (
        pm.patch(f"{BASE}/time-entries/{entry['id']}/", {"hours": "1"}, format="json").status_code
        == 403
    )
    r = emp.patch(f"{BASE}/time-entries/{entry['id']}/", {"hours": "8"}, format="json")
    assert r.status_code == 200 and D(r.data["hours"]) == D("8.00")
    task = pm.get(f"{BASE}/projects/{p['id']}/tasks/").data[0]
    assert D(task["hours_logged"]) == D("9.00")
    assert pm.get(f"{BASE}/projects/{p['id']}/").data["summary"]["hours_logged"] == "9.00"
    # A task with time can't be deleted.
    assert pm.delete(f"{BASE}/tasks/{t['id']}/").status_code == 409
    assert emp.delete(f"{BASE}/time-entries/{entry['id']}/").status_code == 204


def test_permissions(org, make_member, auth_client, pm):
    p = _project(pm)
    sales = auth_client(make_member(org, roles=["Sales Rep"]), org)
    assert sales.get(f"{BASE}/projects/").status_code == 403
    assert sales.post(f"{BASE}/projects/", {"name": "x"}, format="json").status_code == 403
    viewer = auth_client(make_member(org, roles=["Viewer"]), org)
    assert viewer.get(f"{BASE}/projects/{p['id']}/").status_code == 200
    assert (
        viewer.patch(f"{BASE}/projects/{p['id']}/", {"name": "x"}, format="json").status_code == 403
    )


def test_list_filters(pm):
    _project(pm, name="Website", status="active")
    _project(pm, name="Mobile app")
    assert pm.get(f"{BASE}/projects/", {"status": "active"}).data["count"] == 1
    assert pm.get(f"{BASE}/projects/", {"search": "mobile"}).data["count"] == 1
    assert pm.get(f"{BASE}/projects/", {"mine": "1"}).data["count"] == 2


@pytest.mark.django_db(transaction=True)
def test_parallel_moves_keep_positions_unique(org, make_member):
    user = make_member(org, owner=True)
    perms = {"projects.manage_project", "projects.view_project"}
    project = services.save_project(organization=org, actor=user, data={"name": "Race"})
    tasks = [
        services.create_task(
            organization=org, actor=user, permissions=perms, project=project, data={"title": str(i)}
        )
        for i in range(6)
    ]
    errors: list[Exception] = []

    def move(t):
        try:
            services.move_task(
                organization=org, actor=user, permissions=perms, task=t, status="done", position=0
            )
        except Exception as exc:  # pragma: no cover - reported below
            errors.append(exc)
        finally:
            connection.close()

    threads = [threading.Thread(target=move, args=(t,)) for t in tasks[:4]]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert not errors
    for status in ("todo", "done"):
        positions = list(
            Task.objects.filter(project=project, status=status).values_list("position", flat=True)
        )
        assert sorted(positions) == list(range(len(positions)))
    assert Project.objects.count() == 1 and not TimeEntry.objects.exists()


def test_people_lists_active_members_for_managers(pm, emp, staff, boss):
    r = pm.get(f"{BASE}/projects/people/")
    assert r.status_code == 200 and {p["id"] for p in r.data} >= {str(staff.pk), str(boss.pk)}
    assert emp.get(f"{BASE}/projects/people/").status_code == 403
