from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter()
router.register("customers", views.CustomerViewSet, basename="crm-customers")
router.register("contacts", views.ContactViewSet, basename="crm-contacts")
router.register("leads", views.LeadViewSet, basename="crm-leads")
router.register("opportunities", views.OpportunityViewSet, basename="crm-opportunities")
router.register("activities", views.ActivityViewSet, basename="crm-activities")

urlpatterns = router.urls
