"""
Projects API (API_DESIGN §7.7).

Private projects (visibility ``members``) are invisible to non-members: they
404 exactly like another organization's ids. Task writes need project
membership (or ``projects.manage_project``); time entries are always the
caller's own unless they hold ``projects.view_all_time`` (read only).
"""

from __future__ import annotations

from typing import Any

from django.db.models import DecimalField, QuerySet, Sum, Value
from django.db.models.functions import Coalesce
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, status
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from apps.core.exceptions import PermissionDenied
from apps.organizations.context import (
    TenantScopedViewSet,
    current_user,
    tenant_org,
    tenant_permissions,
)
from apps.organizations.models import Membership

from . import permissions as P
from . import selectors, services
from .models import Project, ProjectMember, Task, TimeEntry
from .serializers import (
    MoveInput,
    PersonSerializer,
    ProjectDetailSerializer,
    ProjectInput,
    ProjectMemberInput,
    ProjectMemberSerializer,
    ProjectSerializer,
    TaskInput,
    TaskSerializer,
    TimeEntryInput,
    TimeEntrySerializer,
    TimeEntryUpdateInput,
)


def _ctx(view: Any) -> dict[str, Any]:
    return {"organization": tenant_org(view.request), "actor": current_user(view.request)}


def _validated(view: Any, cls: Any, data: Any, partial: bool = False) -> dict[str, Any]:
    s = cls(data=data, context=view.get_serializer_context(), partial=partial)
    s.is_valid(raise_exception=True)
    return dict(s.validated_data)


def _with_hours(qs: QuerySet[Task]) -> QuerySet[Task]:
    return qs.select_related("project", "assignee").annotate(
        hours_logged=Coalesce(
            Sum("time_entries__hours"),
            Value(0),
            output_field=DecimalField(max_digits=10, decimal_places=2),
        )
    )


class ProjectViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, TenantScopedViewSet):
    queryset = Project.objects.all()
    required_permissions = {
        "list": [P.VIEW_PROJECT],
        "retrieve": [P.VIEW_PROJECT],
        "create": [P.MANAGE_PROJECT],
        "update": [P.MANAGE_PROJECT],
        "partial_update": [P.MANAGE_PROJECT],
        "members": [P.VIEW_PROJECT],  # writes re-checked below
        "tasks": [P.VIEW_PROJECT],  # writes need membership (service)
        "people": [P.MANAGE_PROJECT],
    }

    def get_queryset(self) -> QuerySet[Project]:
        r = self.request
        qs = selectors.visible_projects(tenant_org(r), current_user(r), tenant_permissions(r))
        qs = qs.select_related("customer", "manager")
        p = r.query_params
        if self.action == "list":
            if p.get("status"):
                qs = qs.filter(status__in=p["status"].split(","))
            if p.get("customer"):
                qs = qs.filter(customer_id=p["customer"])
            if s := p.get("search"):
                qs = qs.filter(name__icontains=s) | qs.filter(code__icontains=s)
            if p.get("mine") in ("1", "true"):
                qs = qs.filter(selectors._is_member_q(current_user(r)))
        return qs

    def get_serializer_class(self) -> Any:
        return ProjectSerializer if self.action == "list" else ProjectDetailSerializer

    def _detail(self, project: Project, code: int = status.HTTP_200_OK) -> Response:
        r = self.request
        user, perms = current_user(r), tenant_permissions(r)
        ctx = {
            **self.get_serializer_context(),
            "can_edit_tasks": selectors.can_work_on(project, user, perms),
            "is_member": selectors.is_member(project, user),
        }
        project = Project.objects.select_related("customer", "manager").get(pk=project.pk)
        return Response(ProjectDetailSerializer(project, context=ctx).data, status=code)

    @extend_schema(
        parameters=[OpenApiParameter(n, str) for n in ("status", "customer", "search", "mine")]
    )
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    def retrieve(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return self._detail(self.get_object())

    @extend_schema(request=ProjectInput, responses={201: ProjectDetailSerializer})
    def create(self, request: Request) -> Response:
        data = _validated(self, ProjectInput, request.data)
        return self._detail(services.save_project(**_ctx(self), data=data), status.HTTP_201_CREATED)

    @extend_schema(request=ProjectInput, responses={200: ProjectDetailSerializer})
    def update(self, request: Request, pk: Any = None, partial: bool = False) -> Response:
        project = self.get_object()
        data = _validated(self, ProjectInput, request.data, partial=partial)
        return self._detail(services.save_project(**_ctx(self), data=data, project=project))

    @extend_schema(request=ProjectInput, responses={200: ProjectDetailSerializer})
    def partial_update(self, request: Request, pk: Any = None) -> Response:
        return self.update(request, pk, partial=True)

    @extend_schema(
        methods=["GET"], request=None, responses={200: ProjectMemberSerializer(many=True)}
    )
    @extend_schema(
        methods=["POST"], request=ProjectMemberInput, responses={201: ProjectMemberSerializer}
    )
    @extend_schema(
        methods=["DELETE"], parameters=[OpenApiParameter("user", str)], responses={204: None}
    )
    @action(detail=True, methods=["get", "post", "delete"])
    def members(self, request: Request, pk: Any = None) -> Response:
        """List members (GET), add or change one (POST), remove one (DELETE ?user=)."""
        project = self.get_object()
        if request.method == "GET":
            qs = ProjectMember.objects.filter(project=project).select_related("user")
            return Response(ProjectMemberSerializer(qs, many=True).data)
        if P.MANAGE_PROJECT not in tenant_permissions(request):
            raise PermissionDenied()
        if request.method == "DELETE":
            services.remove_member(
                **_ctx(self), project=project, user_id=request.query_params.get("user")
            )
            return Response(status=status.HTTP_204_NO_CONTENT)
        data = _validated(self, ProjectMemberInput, request.data)
        m = services.add_member(**_ctx(self), project=project, **data)
        return Response(ProjectMemberSerializer(m).data, status=status.HTTP_201_CREATED)

    @extend_schema(responses={200: PersonSerializer(many=True)})
    @action(detail=False, methods=["get"])
    def people(self, request: Request) -> Response:
        """Active members of the organization, to pick project members and managers."""
        rows = (
            Membership.objects.filter(
                organization=tenant_org(request), status=Membership.Status.ACTIVE
            )
            .select_related("user")
            .order_by("user__full_name", "user__email")
        )
        return Response(PersonSerializer([m.user for m in rows], many=True).data)

    @extend_schema(methods=["GET"], request=None, responses={200: TaskSerializer(many=True)})
    @extend_schema(methods=["POST"], request=TaskInput, responses={201: TaskSerializer})
    @action(detail=True, methods=["get", "post"])
    def tasks(self, request: Request, pk: Any = None) -> Response:
        """The project's tasks (the Kanban board), or create one (members only)."""
        project = self.get_object()
        if request.method == "GET":
            qs = _with_hours(project.tasks.all()).order_by("status", "position", "created_at")
            return Response(TaskSerializer(qs, many=True).data)
        data = _validated(self, TaskInput, request.data)
        task = services.create_task(
            **_ctx(self), permissions=tenant_permissions(request), project=project, data=data
        )
        return Response(
            TaskSerializer(_with_hours(Task.objects.filter(pk=task.pk)).get()).data,
            status=status.HTTP_201_CREATED,
        )


class TaskViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.DestroyModelMixin,
    TenantScopedViewSet,
):
    serializer_class = TaskSerializer
    queryset = Task.objects.all()
    required_permissions = {
        "list": [P.VIEW_PROJECT],
        "retrieve": [P.VIEW_PROJECT],
        "update": [P.VIEW_PROJECT],
        "partial_update": [P.VIEW_PROJECT],
        "destroy": [P.VIEW_PROJECT],
        "move": [P.VIEW_PROJECT],
    }

    def get_queryset(self) -> QuerySet[Task]:
        r = self.request
        qs = _with_hours(
            selectors.visible_tasks(tenant_org(r), current_user(r), tenant_permissions(r))
        )
        p = r.query_params
        if self.action == "list":
            if p.get("project"):
                qs = qs.filter(project_id=p["project"])
            if p.get("status"):
                qs = qs.filter(status__in=p["status"].split(","))
            if p.get("assignee") == "me":
                qs = qs.filter(assignee=current_user(r))
            elif p.get("assignee"):
                qs = qs.filter(assignee_id=p["assignee"])
            qs = qs.order_by("due_date", "status", "position")
        return qs

    def _out(self, task: Task) -> Response:
        return Response(TaskSerializer(self.get_queryset().get(pk=task.pk)).data)

    @extend_schema(parameters=[OpenApiParameter(n, str) for n in ("project", "status", "assignee")])
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    @extend_schema(request=TaskInput, responses={200: TaskSerializer})
    def update(self, request: Request, pk: Any = None, partial: bool = False) -> Response:
        task = self.get_object()
        data = _validated(self, TaskInput, request.data, partial=partial)
        task = services.update_task(
            **_ctx(self), permissions=tenant_permissions(request), task=task, data=data
        )
        return self._out(task)

    @extend_schema(request=TaskInput, responses={200: TaskSerializer})
    def partial_update(self, request: Request, pk: Any = None) -> Response:
        return self.update(request, pk, partial=True)

    def destroy(self, request: Request, *args: Any, pk: Any = None, **kwargs: Any) -> Response:
        services.delete_task(
            **_ctx(self), permissions=tenant_permissions(request), task=self.get_object()
        )
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(request=MoveInput, responses={200: TaskSerializer})
    @action(detail=True, methods=["post"])
    def move(self, request: Request, pk: Any = None) -> Response:
        """Kanban drag and drop: ``{status, position}``."""
        task = self.get_object()
        data = _validated(self, MoveInput, request.data)
        task = services.move_task(
            **_ctx(self),
            permissions=tenant_permissions(request),
            task=task,
            status=data["status"],
            position=data.get("position"),
        )
        return self._out(task)


class TimeEntryViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.DestroyModelMixin,
    TenantScopedViewSet,
):
    serializer_class = TimeEntrySerializer
    queryset = TimeEntry.objects.all()
    required_permissions = {
        "list": [],  # own entries; everyone's with projects.view_all_time
        "retrieve": [],
        "create": [P.LOG_TIME],
        "update": [P.LOG_TIME],
        "partial_update": [P.LOG_TIME],
        "destroy": [P.LOG_TIME],
    }

    def get_queryset(self) -> QuerySet[TimeEntry]:
        r = self.request
        qs = selectors.visible_time(tenant_org(r), current_user(r), tenant_permissions(r))
        qs = qs.select_related("task__project", "user")
        p = r.query_params
        if self.action == "list":
            if p.get("project"):
                qs = qs.filter(task__project_id=p["project"])
            if p.get("task"):
                qs = qs.filter(task_id=p["task"])
            if p.get("user") == "me":
                qs = qs.filter(user=current_user(r))
            elif p.get("user"):
                qs = qs.filter(user_id=p["user"])
            if p.get("from"):
                qs = qs.filter(work_date__gte=p["from"])
            if p.get("to"):
                qs = qs.filter(work_date__lte=p["to"])
        return qs

    @extend_schema(
        parameters=[OpenApiParameter(n, str) for n in ("project", "task", "user", "from", "to")]
    )
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    @extend_schema(request=TimeEntryInput, responses={201: TimeEntrySerializer})
    def create(self, request: Request) -> Response:
        data = _validated(self, TimeEntryInput, request.data)
        entry = services.log_time(**_ctx(self), data=data)
        return Response(TimeEntrySerializer(entry).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=TimeEntryUpdateInput, responses={200: TimeEntrySerializer})
    def update(self, request: Request, pk: Any = None, partial: bool = False) -> Response:
        entry = self.get_object()
        data = _validated(self, TimeEntryUpdateInput, request.data, partial=True)
        entry = services.update_time(**_ctx(self), entry=entry, data=data)
        return Response(TimeEntrySerializer(entry).data)

    @extend_schema(request=TimeEntryUpdateInput, responses={200: TimeEntrySerializer})
    def partial_update(self, request: Request, pk: Any = None) -> Response:
        return self.update(request, pk, partial=True)

    def destroy(self, request: Request, *args: Any, pk: Any = None, **kwargs: Any) -> Response:
        services.delete_time(**_ctx(self), entry=self.get_object())
        return Response(status=status.HTTP_204_NO_CONTENT)
