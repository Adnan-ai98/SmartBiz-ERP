from django.urls import path
from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter()
router.register("webhooks", views.WebhookSubscriptionViewSet, basename="automation-webhooks")
router.register("events", views.OutboxEventViewSet, basename="automation-events")
router.register("deliveries", views.WebhookDeliveryViewSet, basename="automation-deliveries")
router.register("api-keys", views.ApiKeyViewSet, basename="automation-api-keys")
router.register("inbound-events", views.InboundEventViewSet, basename="automation-inbound-events")

urlpatterns = [
    path("event-types/", views.EventTypesView.as_view(), name="automation-event-types"),
    *router.urls,
]
