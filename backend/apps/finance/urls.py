from django.urls import path
from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter()
router.register("accounts", views.AccountViewSet, basename="finance-accounts")
router.register("fiscal-years", views.FiscalYearViewSet, basename="finance-fiscal-years")
router.register("periods", views.PeriodViewSet, basename="finance-periods")
router.register("journal-entries", views.JournalEntryViewSet, basename="finance-journal-entries")
router.register("tax-rates", views.TaxRateViewSet, basename="finance-tax-rates")
router.register("payment-methods", views.PaymentMethodViewSet, basename="finance-payment-methods")

urlpatterns = [
    path("posting-config/", views.PostingConfigView.as_view(), name="finance-posting-config"),
    path("reports/trial-balance/", views.TrialBalanceView.as_view(), name="finance-trial-balance"),
    path(
        "reports/profit-and-loss/",
        views.ProfitAndLossView.as_view(),
        name="finance-profit-and-loss",
    ),
    path("reports/balance-sheet/", views.BalanceSheetView.as_view(), name="finance-balance-sheet"),
    *router.urls,
]
