from django.contrib import admin
from django.urls import URLPattern, URLResolver, include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from apps.inventory.views import InventoryReconciliationView
from apps.organizations.urls import auth_urlpatterns
from apps.procurement.views import APAgingView
from apps.sales.views import ARAgingView

api_v1: list[URLPattern | URLResolver] = [
    path("", include("apps.core.urls")),
    path("auth/", include(auth_urlpatterns)),
    path("auth/", include("apps.accounts.urls")),
    path("", include("apps.organizations.urls")),
    # Lives in inventory (it reads stock) but is a finance report; config wires it to avoid finance -> inventory.
    path(
        "finance/reports/inventory-reconciliation/",
        InventoryReconciliationView.as_view(),
        name="finance-inventory-reconciliation",
    ),
    path("finance/reports/ar-aging/", ARAgingView.as_view(), name="finance-ar-aging"),
    path("finance/reports/ap-aging/", APAgingView.as_view(), name="finance-ap-aging"),
    path("finance/", include("apps.finance.urls")),
    path("inventory/", include("apps.inventory.urls")),
    path("crm/", include("apps.crm.urls")),
    path("sales/", include("apps.sales.urls")),
    path("procurement/", include("apps.procurement.urls")),
    path("hr/", include("apps.hr.urls")),
    path("projects/", include("apps.projects.urls")),
    path("automation/", include("apps.automation.urls")),
    path("integrations/n8n/", include("apps.integrations.urls")),
    path("ai/", include("apps.ai_assistant.urls")),
    path("reports/", include("apps.reports.urls")),
    path("schema/", SpectacularAPIView.as_view(), name="schema"),
    path("docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
]

urlpatterns = [
    path("admin/", admin.site.urls),
    path("health/", include("apps.core.health_urls")),
    path("api/v1/", include(api_v1)),
]
