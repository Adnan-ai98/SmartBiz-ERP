from django.urls import path
from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter()
router.register("categories", views.CategoryViewSet, basename="inventory-categories")
router.register("units", views.UnitViewSet, basename="inventory-units")
router.register("products", views.ProductViewSet, basename="inventory-products")
router.register("warehouses", views.WarehouseViewSet, basename="inventory-warehouses")
router.register("stock-levels", views.StockLevelViewSet, basename="inventory-stock-levels")
router.register("movements", views.MovementViewSet, basename="inventory-movements")

urlpatterns = [
    path("adjustments/", views.AdjustmentView.as_view(), name="inventory-adjustments"),
    path("opening-stock/", views.OpeningStockView.as_view(), name="inventory-opening-stock"),
    path("transfers/", views.TransferView.as_view(), name="inventory-transfers"),
    path("reports/valuation/", views.ValuationView.as_view(), name="inventory-valuation"),
    *router.urls,
]
