from django.urls import path
from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter()
router.register("quotations", views.QuotationViewSet, basename="sales-quotations")
router.register("orders", views.SalesOrderViewSet, basename="sales-orders")
router.register("deliveries", views.DeliveryViewSet, basename="sales-deliveries")
router.register("returns", views.SalesReturnViewSet, basename="sales-returns")
router.register("invoices", views.InvoiceViewSet, basename="sales-invoices")
router.register("credit-notes", views.CreditNoteViewSet, basename="sales-credit-notes")
router.register("payments", views.CustomerPaymentViewSet, basename="sales-payments")

urlpatterns = [
    path(
        "reports/receivables-reconciliation/",
        views.ReceivablesReconciliationView.as_view(),
        name="sales-receivables-reconciliation",
    ),
    path("reports/summary/", views.SalesSummaryView.as_view(), name="sales-summary"),
    *router.urls,
]
