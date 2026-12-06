from django.urls import path

from . import views

urlpatterns = [
    path("reports/daily-summary/", views.DailySummaryView.as_view(), name="n8n-daily-summary"),
    path("invoices/overdue/", views.OverdueInvoicesView.as_view(), name="n8n-overdue-invoices"),
    path("stock/low/", views.LowStockView.as_view(), name="n8n-low-stock"),
    path(
        "employees/<uuid:pk>/onboarding/",
        views.EmployeeOnboardingView.as_view(),
        name="n8n-employee-onboarding",
    ),
    path("callbacks/", views.CallbackView.as_view(), name="n8n-callbacks"),
    path(
        "actions/create-purchase-request/",
        views.CreatePurchaseRequestView.as_view(),
        name="n8n-create-purchase-request",
    ),
]
