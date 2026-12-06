from __future__ import annotations

from typing import Any

from django.contrib.auth import get_user_model
from rest_framework import serializers

from apps.crm.models import Customer
from apps.organizations.models import Membership
from apps.organizations.tenancy import TenantPrimaryKeyRelatedField

from .models import (
    MemberRole,
    Priority,
    Project,
    ProjectMember,
    ProjectStatus,
    Task,
    TaskStatus,
    TimeEntry,
    Visibility,
)

User = get_user_model()


class OrgUserField(serializers.PrimaryKeyRelatedField):
    """A user id, accepted only if that user is an active member of the request's org."""

    def __init__(self, **kw: Any) -> None:
        super().__init__(queryset=User.objects.all(), **kw)

    def get_queryset(self) -> Any:
        org = self.context.get("organization") or getattr(
            self.context.get("request"), "organization", None
        )
        if org is None:
            return User.objects.none()
        members = Membership.objects.filter(
            organization=org, status=Membership.Status.ACTIVE
        ).values("user_id")
        return User.objects.filter(pk__in=members)


def _user(u: Any) -> dict[str, Any] | None:
    return {"id": str(u.pk), "full_name": u.full_name or u.email} if u else None


class PersonSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    full_name = serializers.SerializerMethodField()
    email = serializers.EmailField()

    def get_full_name(self, obj: Any) -> str:
        return str(obj.full_name or obj.email)


# ------------------------------------------------------------------ projects
class ProjectInput(serializers.Serializer):
    code = serializers.CharField(max_length=40, required=False, allow_blank=True)
    name = serializers.CharField(max_length=200)
    description = serializers.CharField(required=False, allow_blank=True)
    customer = TenantPrimaryKeyRelatedField(
        queryset=Customer.objects.all(), required=False, allow_null=True
    )
    manager = OrgUserField(required=False, allow_null=True)
    status = serializers.ChoiceField(choices=ProjectStatus.choices, required=False)
    visibility = serializers.ChoiceField(choices=Visibility.choices, required=False)
    start_date = serializers.DateField(required=False, allow_null=True)
    end_date = serializers.DateField(required=False, allow_null=True)
    budget = serializers.DecimalField(max_digits=18, decimal_places=2, min_value=0, required=False)


class ProjectSerializer(serializers.ModelSerializer):
    customer = serializers.SerializerMethodField()
    manager = serializers.SerializerMethodField()

    class Meta:
        model = Project
        fields = [
            "id",
            "code",
            "name",
            "description",
            "customer",
            "manager",
            "status",
            "visibility",
            "start_date",
            "end_date",
            "budget",
            "created_at",
        ]

    def get_customer(self, obj: Project) -> dict[str, Any] | None:
        return {"id": str(obj.customer.pk), "name": obj.customer.name} if obj.customer else None

    def get_manager(self, obj: Project) -> dict[str, Any] | None:
        return _user(obj.manager)


class ProjectDetailSerializer(ProjectSerializer):
    summary = serializers.SerializerMethodField()
    can_edit_tasks = serializers.SerializerMethodField()
    is_member = serializers.SerializerMethodField()

    class Meta(ProjectSerializer.Meta):
        fields = [*ProjectSerializer.Meta.fields, "summary", "can_edit_tasks", "is_member"]

    def get_summary(self, obj: Project) -> dict[str, Any]:
        from .selectors import project_summary

        return project_summary(obj)

    def get_can_edit_tasks(self, obj: Project) -> bool:
        return bool(self.context.get("can_edit_tasks"))

    def get_is_member(self, obj: Project) -> bool:
        return bool(self.context.get("is_member"))


class ProjectMemberInput(serializers.Serializer):
    user = OrgUserField()
    role = serializers.ChoiceField(choices=MemberRole.choices, default=MemberRole.MEMBER)


class ProjectMemberSerializer(serializers.ModelSerializer):
    user = serializers.SerializerMethodField()

    class Meta:
        model = ProjectMember
        fields = ["id", "user", "role", "created_at"]

    def get_user(self, obj: ProjectMember) -> dict[str, Any] | None:
        return _user(obj.user)


# ------------------------------------------------------------------ tasks
class TaskInput(serializers.Serializer):
    title = serializers.CharField(max_length=200)
    description = serializers.CharField(required=False, allow_blank=True)
    assignee = OrgUserField(required=False, allow_null=True)
    status = serializers.ChoiceField(choices=TaskStatus.choices, required=False)
    priority = serializers.ChoiceField(choices=Priority.choices, required=False)
    due_date = serializers.DateField(required=False, allow_null=True)
    parent_task = TenantPrimaryKeyRelatedField(
        queryset=Task.objects.all(), required=False, allow_null=True
    )


class TaskSerializer(serializers.ModelSerializer):
    assignee = serializers.SerializerMethodField()
    project = serializers.SerializerMethodField()
    hours_logged = serializers.DecimalField(
        max_digits=10, decimal_places=2, read_only=True, default=None
    )

    class Meta:
        model = Task
        fields = [
            "id",
            "project",
            "parent_task",
            "title",
            "description",
            "assignee",
            "status",
            "priority",
            "due_date",
            "position",
            "completed_at",
            "hours_logged",
            "created_at",
        ]

    def get_assignee(self, obj: Task) -> dict[str, Any] | None:
        return _user(obj.assignee)

    def get_project(self, obj: Task) -> dict[str, Any]:
        return {"id": str(obj.project_id), "code": obj.project.code, "name": obj.project.name}


class MoveInput(serializers.Serializer):
    status = serializers.ChoiceField(choices=TaskStatus.choices)
    position = serializers.IntegerField(min_value=0, required=False, allow_null=True)


# ------------------------------------------------------------------ time
class TimeEntryInput(serializers.Serializer):
    task = TenantPrimaryKeyRelatedField(queryset=Task.objects.select_related("project"))
    work_date = serializers.DateField()
    hours = serializers.DecimalField(max_digits=5, decimal_places=2, min_value=0)
    note = serializers.CharField(max_length=255, required=False, allow_blank=True)


class TimeEntryUpdateInput(TimeEntryInput):
    task = TenantPrimaryKeyRelatedField(
        queryset=Task.objects.select_related("project"), required=False
    )
    work_date = serializers.DateField(required=False)
    hours = serializers.DecimalField(max_digits=5, decimal_places=2, min_value=0, required=False)


class TimeEntrySerializer(serializers.ModelSerializer):
    user = serializers.SerializerMethodField()
    task = serializers.SerializerMethodField()

    class Meta:
        model = TimeEntry
        fields = ["id", "task", "user", "work_date", "hours", "note", "created_at"]

    def get_user(self, obj: TimeEntry) -> dict[str, Any] | None:
        return _user(obj.user)

    def get_task(self, obj: TimeEntry) -> dict[str, Any]:
        p = obj.task.project
        return {
            "id": str(obj.task_id),
            "title": obj.task.title,
            "project": {"id": str(p.pk), "code": p.code, "name": p.name},
        }
