"""Who can see and change what in a project (PRJ-03)."""

from __future__ import annotations

from collections.abc import Iterable
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from django.db.models import Count, Exists, OuterRef, Q, QuerySet, Sum

from . import permissions as P
from .models import Project, ProjectMember, Task, TimeEntry, Visibility

if TYPE_CHECKING:
    from apps.accounts.models import User
    from apps.organizations.models import Organization


def _is_member_q(user: User) -> Q:
    return Q(manager=user) | Q(
        Exists(ProjectMember.objects.filter(project=OuterRef("pk"), user=user))
    )


def visible_projects(
    organization: Organization, user: User, permissions: Iterable[str]
) -> QuerySet[Project]:
    qs = Project.objects.filter(organization=organization)
    perms = set(permissions)
    if P.MANAGE_PROJECT in perms:
        return qs
    if P.VIEW_PROJECT in perms:
        return qs.filter(Q(visibility=Visibility.ORGANIZATION) | _is_member_q(user))
    return qs.filter(_is_member_q(user))


def is_member(project: Project, user: User) -> bool:
    return (
        project.manager_id == user.pk
        or ProjectMember.objects.filter(project=project, user=user).exists()
    )


def can_work_on(project: Project, user: User, permissions: Iterable[str]) -> bool:
    """Create, edit and move tasks: project members, or anyone who manages projects."""
    return P.MANAGE_PROJECT in set(permissions) or is_member(project, user)


def visible_tasks(
    organization: Organization, user: User, permissions: Iterable[str]
) -> QuerySet[Task]:
    return Task.objects.filter(
        organization=organization,
        project__in=visible_projects(organization, user, permissions),
    )


def visible_time(
    organization: Organization, user: User, permissions: Iterable[str]
) -> QuerySet[TimeEntry]:
    qs = TimeEntry.objects.filter(organization=organization)
    if P.VIEW_ALL_TIME not in set(permissions):
        return qs.filter(user=user)
    return qs.filter(
        Q(user=user) | Q(task__project__in=visible_projects(organization, user, permissions))
    )


def project_summary(project: Project) -> dict[str, Any]:
    by_status = dict(
        project.tasks.values_list("status").annotate(n=Count("id")).values_list("status", "n")
    )
    hours = TimeEntry.objects.filter(task__project=project).aggregate(h=Sum("hours"))["h"]
    return {
        "tasks_by_status": by_status,
        "tasks_total": sum(by_status.values()),
        "hours_logged": str(hours or Decimal("0")),
    }
