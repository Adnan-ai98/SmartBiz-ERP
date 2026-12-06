from django.urls import path

from .views import MetaView, PendingDecisionsView

urlpatterns = [
    path("meta/", MetaView.as_view(), name="meta"),
    path("meta/decisions/", PendingDecisionsView.as_view(), name="meta-decisions"),
]
