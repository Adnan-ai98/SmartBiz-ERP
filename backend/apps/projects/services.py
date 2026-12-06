"""Project services: every write is one transaction and leaves an audit row."""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from apps.audit.services import record
from apps.core.exceptions import (
    BusinessRuleViolation,
    NotFound,
    PermissionDenied,
    ValidationFailed,
)
from apps.organizations.models import Membership
from apps.organizations.services import local_today, next_document_number

from . import selectors
from .models import (
    MemberRole,
    Project,
    ProjectMember,
    ProjectStatus,
    Task,
    TaskStatus,
    TimeEntry,
    Visibility,
)

if TYPE_CHECKING:
    from apps.accounts.models import User
    from apps.organizations.models import Organization

PROJECT_FIELDS = (
    "name",
    "description",
    "customer",
    "manager",
    "status",
    "visibility",
    "start_date",
    "end_date",
    "budget",
)
TASK_FIELDS = ("title", "description", "assignee", "priority", "due_date", "parent_task")
CLOSED = (ProjectStatus.COMPLETED, ProjectStatus.CANCELLED)


def _audit(
    organization: Organization, actor: User | None, action: str, obj: Any, **changes: Any
) -> None:
    record(
        organization=organization,
        actor=actor,
        action=f"projects.{action}",
        entity_type=obj._meta.model_name,
        entity_id=obj.pk,
        entity_label=str(obj)[:200],
        changes={k: str(v) for k, v in changes.items()},
    )


def _require_org_member(organization: Organization, user: Any, field: str) -> None:
    if user is None:
        return
    if not Membership.objects.filter(
        organization=organization, user=user, status=Membership.Status.ACTIVE
    ).exists():
        raise ValidationFailed(field_errors={field: ["Not an active member of this organization."]})


def _same_org(organization: Organization, obj: Any, field: str) -> Any:
    if obj is not None and obj.organization_id != organization.pk:
        raise ValidationFailed(field_errors={field: ["Not found."]})
    return obj


# ------------------------------------------------------------------ projects
@transaction.atomic
def save_project(
    *, organization: Organization, actor: User, data: dict[str, Any], project: Project | None = None
) -> Project:
    creating = project is None
    if project is None:
        project = Project(organization=organization, created_by=actor)
        code = (data.get("code") or "").strip()
        project.code = code or next_document_number(
            organization=organization, doc_type="project", prefix="PRJ", padding=4
        )
        if Project.objects.filter(organization=organization, code=project.code).exists():
            raise ValidationFailed(field_errors={"code": ["Another project uses this code."]})
        data.setdefault("manager", actor)
    for f in PROJECT_FIELDS:
        if f in data:
            setattr(project, f, data[f])
    _same_org(organization, project.customer, "customer")
    _require_org_member(organization, project.manager, "manager")
    if project.start_date and project.end_date and project.end_date < project.start_date:
        raise ValidationFailed(field_errors={"end_date": ["Must be on or after the start date."]})
    if project.budget is not None and Decimal(project.budget) < 0:
        raise ValidationFailed(field_errors={"budget": ["Cannot be negative."]})
    project.updated_by = actor
    project.save()
    if project.manager_id:
        ProjectMember.objects.update_or_create(
            organization=organization,
            project=project,
            user_id=project.manager_id,
            defaults={"role": MemberRole.MANAGER, "updated_by": actor},
        )
    _audit(
        organization,
        actor,
        "project_created" if creating else "project_updated",
        project,
        status=project.status,
        visibility=project.visibility,
    )
    return project


@transaction.atomic
def add_member(
    *, organization: Organization, actor: User, project: Project, user: Any, role: str
) -> ProjectMember:
    _require_org_member(organization, user, "user")
    member, _ = ProjectMember.objects.update_or_create(
        organization=organization,
        project=project,
        user=user,
        defaults={"role": role, "created_by": actor, "updated_by": actor},
    )
    _audit(organization, actor, "member_added", project, user=user.pk, role=role)
    return member


@transaction.atomic
def remove_member(
    *, organization: Organization, actor: User, project: Project, user_id: Any
) -> None:
    if str(project.manager_id) == str(user_id):
        raise BusinessRuleViolation(
            "Choose another project manager before removing this person.", code="manager_member"
        )
    deleted, _ = ProjectMember.objects.filter(project=project, user_id=user_id).delete()
    if not deleted:
        raise NotFound("This person isn't a member of the project.")
    _audit(organization, actor, "member_removed", project, user=user_id)


# ------------------------------------------------------------------ tasks
def _check_task_refs(organization: Organization, project: Project, data: dict[str, Any]) -> None:
    parent = data.get("parent_task")
    if parent is not None and parent.project_id != project.pk:
        raise ValidationFailed(
            field_errors={"parent_task": ["Must be a task of the same project."]}
        )
    assignee = data.get("assignee")
    if assignee is not None:
        _require_org_member(organization, assignee, "assignee")
        if project.visibility == Visibility.MEMBERS and not selectors.is_member(project, assignee):
            raise ValidationFailed(
                field_errors={"assignee": ["Add this person to the private project first."]}
            )


def _require_open(project: Project) -> None:
    if project.status in CLOSED:
        raise BusinessRuleViolation(
            f"This project is {project.status}; reopen it to change tasks.", code="project_closed"
        )


def _require_worker(project: Project, actor: User, permissions: Iterable[str]) -> None:
    if not selectors.can_work_on(project, actor, permissions):
        raise PermissionDenied("Only project members can change its tasks.")


@transaction.atomic
def create_task(
    *,
    organization: Organization,
    actor: User,
    permissions: Iterable[str],
    project: Project,
    data: dict[str, Any],
) -> Task:
    project = Project.objects.select_for_update().get(pk=project.pk)
    _require_worker(project, actor, permissions)
    _require_open(project)
    _check_task_refs(organization, project, data)
    status = data.get("status") or TaskStatus.TODO
    last = project.tasks.filter(status=status).order_by("-position").first()
    task = Task(
        organization=organization,
        project=project,
        status=status,
        position=(last.position + 1) if last else 0,
        created_by=actor,
        updated_by=actor,
        completed_at=timezone.now() if status == TaskStatus.DONE else None,
    )
    for f in TASK_FIELDS:
        if f in data:
            setattr(task, f, data[f])
    task.save()
    _audit(organization, actor, "task_created", task, project=project.code)
    return task


@transaction.atomic
def update_task(
    *,
    organization: Organization,
    actor: User,
    permissions: Iterable[str],
    task: Task,
    data: dict[str, Any],
) -> Task:
    task = Task.objects.select_related("project").select_for_update(of=("self",)).get(pk=task.pk)
    _require_worker(task.project, actor, permissions)
    _require_open(task.project)
    _check_task_refs(organization, task.project, data)
    if data.get("parent_task") is not None and data["parent_task"].pk == task.pk:
        raise ValidationFailed(field_errors={"parent_task": ["A task can't be its own parent."]})
    for f in TASK_FIELDS:
        if f in data:
            setattr(task, f, data[f])
    task.updated_by = actor
    task.save()
    if "status" in data and data["status"] != task.status:
        return move_task(
            organization=organization,
            actor=actor,
            permissions=permissions,
            task=task,
            status=data["status"],
            position=None,
        )
    _audit(organization, actor, "task_updated", task)
    return task


@transaction.atomic
def move_task(
    *,
    organization: Organization,
    actor: User,
    permissions: Iterable[str],
    task: Task,
    status: str,
    position: int | None,
) -> Task:
    """Kanban move: put the task at ``position`` in the ``status`` column and
    renumber both columns 0..n-1, so positions never collide or leave gaps."""
    project = Project.objects.select_for_update().get(pk=task.project_id)  # serialises moves
    _require_worker(project, actor, permissions)
    _require_open(project)
    task = Task.objects.get(pk=task.pk)
    old_status = task.status
    column = list(
        project.tasks.filter(status=status).exclude(pk=task.pk).order_by("position", "created_at")
    )
    index = len(column) if position is None else max(0, min(int(position), len(column)))
    column.insert(index, task)
    task.status = status
    if status == TaskStatus.DONE and old_status != TaskStatus.DONE:
        task.completed_at = timezone.now()
    elif status != TaskStatus.DONE:
        task.completed_at = None
    for i, t in enumerate(column):
        t.position = i
    task.updated_by = actor
    Task.objects.bulk_update(column, ["position"])
    task.save(update_fields=["status", "position", "completed_at", "updated_by", "updated_at"])
    if old_status != status:
        rest = list(project.tasks.filter(status=old_status).order_by("position", "created_at"))
        for i, t in enumerate(rest):
            t.position = i
        Task.objects.bulk_update(rest, ["position"])
    _audit(organization, actor, "task_moved", task, from_status=old_status, to_status=status)
    return task


@transaction.atomic
def delete_task(
    *, organization: Organization, actor: User, permissions: Iterable[str], task: Task
) -> None:
    _require_worker(task.project, actor, permissions)
    _require_open(task.project)
    if task.time_entries.exists() or TimeEntry.objects.filter(task__parent_task=task).exists():
        raise BusinessRuleViolation(
            "Time is logged against this task; it can't be deleted.", code="task_has_time"
        )
    _audit(organization, actor, "task_deleted", task, project=task.project.code)
    task.delete()


# ------------------------------------------------------------------ time entries
DAY_LIMIT = Decimal("24")


def _check_time(
    organization: Organization,
    actor: User,
    task: Task,
    work_date: dt.date,
    hours: Decimal,
    exclude: Any = None,
) -> None:
    if not selectors.is_member(task.project, actor):
        raise PermissionDenied("You can only log time on projects you are a member of.")
    if task.project.status == ProjectStatus.CANCELLED:
        raise BusinessRuleViolation("This project is cancelled.", code="project_closed")
    if work_date > local_today(organization):
        raise ValidationFailed(field_errors={"work_date": ["Can't log time in the future."]})
    if hours <= 0 or hours > DAY_LIMIT:
        raise ValidationFailed(field_errors={"hours": ["Must be more than 0 and at most 24."]})
    day = TimeEntry.objects.filter(organization=organization, user=actor, work_date=work_date)
    if exclude is not None:
        day = day.exclude(pk=exclude)
    already = day.aggregate(h=Sum("hours"))["h"] or Decimal("0")
    if already + hours > DAY_LIMIT:
        raise ValidationFailed(
            field_errors={
                "hours": [f"You already logged {already} h on {work_date}; a day has 24."]
            }
        )


@transaction.atomic
def log_time(*, organization: Organization, actor: User, data: dict[str, Any]) -> TimeEntry:
    task: Task = data["task"]
    # Lock the user's membership row so two parallel entries can't both pass the 24 h check.
    Membership.objects.select_for_update().filter(organization=organization, user=actor).first()
    _check_time(organization, actor, task, data["work_date"], data["hours"])
    entry = TimeEntry.objects.create(
        organization=organization,
        task=task,
        user=actor,
        work_date=data["work_date"],
        hours=data["hours"],
        note=data.get("note", ""),
        created_by=actor,
        updated_by=actor,
    )
    _audit(organization, actor, "time_logged", entry, task=task.pk, hours=entry.hours)
    return entry


@transaction.atomic
def update_time(
    *, organization: Organization, actor: User, entry: TimeEntry, data: dict[str, Any]
) -> TimeEntry:
    if entry.user_id != actor.pk:
        raise PermissionDenied("You can only change your own time entries.")
    Membership.objects.select_for_update().filter(organization=organization, user=actor).first()
    task = data.get("task", entry.task)
    work_date = data.get("work_date", entry.work_date)
    hours = data.get("hours", entry.hours)
    _check_time(organization, actor, task, work_date, hours, exclude=entry.pk)
    entry.task, entry.work_date, entry.hours = task, work_date, hours
    entry.note = data.get("note", entry.note)
    entry.updated_by = actor
    entry.save()
    _audit(organization, actor, "time_updated", entry, hours=entry.hours)
    return entry


@transaction.atomic
def delete_time(*, organization: Organization, actor: User, entry: TimeEntry) -> None:
    if entry.user_id != actor.pk:
        raise PermissionDenied("You can only delete your own time entries.")
    _audit(organization, actor, "time_deleted", entry, hours=entry.hours)
    entry.delete()
