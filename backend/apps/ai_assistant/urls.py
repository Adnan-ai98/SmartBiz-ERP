from django.urls import path
from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter()
router.register("conversations", views.ConversationViewSet, basename="ai-conversations")

urlpatterns = [
    path("tools/", views.ToolsView.as_view(), name="ai-tools"),
    path("usage/", views.UsageView.as_view(), name="ai-usage"),
    *router.urls,
]
