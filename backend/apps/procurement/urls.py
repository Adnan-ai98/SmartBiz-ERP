from django.urls import path
from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter()
router.register("suppliers", views.SupplierViewSet, basename="procurement-suppliers")
router.register("orders", views.PurchaseOrderViewSet, basename="procurement-orders")
router.register("receipts", views.GoodsReceiptViewSet, basename="procurement-receipts")
router.register("bills", views.SupplierBillViewSet, basename="procurement-bills")
router.register("payments", views.SupplierPaymentViewSet, basename="procurement-payments")
router.register(
    "purchase-requests", views.PurchaseRequestViewSet, basename="procurement-purchase-requests"
)

urlpatterns = [
    path(
        "reports/payables-reconciliation/",
        views.PayablesReconciliationView.as_view(),
        name="procurement-payables-reconciliation",
    ),
    *router.urls,
]
