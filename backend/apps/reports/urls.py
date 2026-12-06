from django.urls import path
from rest_framework.routers import SimpleRouter

from . import views
from .registry import REPORTS

router = SimpleRouter()
router.register("exports", views.ExportViewSet, basename="report-exports")

urlpatterns = [
    path("", views.ReportCatalogView.as_view(), name="reports-catalog"),
    path("dashboard/kpis/", views.DashboardKpisView.as_view(), name="dashboard-kpis"),
    path(
        "dashboard/charts/sales-trend/", views.SalesTrendChart.as_view(), name="chart-sales-trend"
    ),
    path(
        "dashboard/charts/top-products/",
        views.TopProductsChart.as_view(),
        name="chart-top-products",
    ),
    path(
        "dashboard/charts/receivables-aging/",
        views.ReceivablesAgingChart.as_view(),
        name="chart-receivables-aging",
    ),
    path(
        "dashboard/charts/expenses-by-category/",
        views.ExpensesChart.as_view(),
        name="chart-expenses-by-category",
    ),
    path("daily-summaries/", views.DailySummaryView.as_view(), name="reports-daily-summaries"),
    path(
        "exports/download/<str:token>/",
        views.ExportDownloadView.as_view(),
        name="report-export-download",
    ),
    *[
        path(f"{r.slug}/", views.ReportView.as_view(report_key=r.key), name=f"report-{r.slug}")
        for r in REPORTS.values()
    ],
    *router.urls,
]
