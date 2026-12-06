from django.urls import path
from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter()
router.register("admin/members", views.MemberViewSet, basename="admin-members")
router.register("admin/invitations", views.InvitationViewSet, basename="admin-invitations")
router.register("admin/roles", views.RoleViewSet, basename="admin-roles")
router.register("admin/audit-logs", views.AuditLogViewSet, basename="admin-audit-logs")

auth_urlpatterns = [
    path("register/", views.RegisterView.as_view(), name="auth-register"),
    path("me/organizations/", views.MyOrganizationsView.as_view(), name="auth-me-organizations"),
    path("me/permissions/", views.MyPermissionsView.as_view(), name="auth-me-permissions"),
]

urlpatterns = [
    path("organization/", views.OrganizationView.as_view(), name="organization"),
    path("admin/permissions/", views.PermissionListView.as_view(), name="admin-permissions"),
    path("invitations/preview/", views.InvitationPreviewView.as_view(), name="invitation-preview"),
    path("invitations/accept/", views.InvitationAcceptView.as_view(), name="invitation-accept"),
    *router.urls,
]
