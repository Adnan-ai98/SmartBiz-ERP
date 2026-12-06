from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter()
router.register("projects", views.ProjectViewSet, basename="projects")
router.register("tasks", views.TaskViewSet, basename="project-tasks")
router.register("time-entries", views.TimeEntryViewSet, basename="time-entries")

urlpatterns = router.urls
