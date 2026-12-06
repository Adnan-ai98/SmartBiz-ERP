from django.urls import path
from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter()
router.register("departments", views.DepartmentViewSet, basename="hr-departments")
router.register("designations", views.DesignationViewSet, basename="hr-designations")
router.register("employees", views.EmployeeViewSet, basename="hr-employees")
router.register("leave-types", views.LeaveTypeViewSet, basename="hr-leave-types")
router.register("leave-requests", views.LeaveRequestViewSet, basename="hr-leave-requests")
router.register("salary-components", views.SalaryComponentViewSet, basename="hr-salary-components")
router.register("payroll-runs", views.PayrollRunViewSet, basename="hr-payroll-runs")
router.register("payslips", views.PayslipViewSet, basename="hr-payslips")

urlpatterns = [
    path("me/", views.MyProfileView.as_view(), name="hr-me"),
    path("me/payslips/", views.MyPayslipsView.as_view(), name="hr-me-payslips"),
    path("me/payslips/<uuid:pk>/", views.MyPayslipDetailView.as_view(), name="hr-me-payslip"),
    path("me/leave-requests/", views.MyLeaveRequestsView.as_view(), name="hr-me-leave-requests"),
    path("me/leave-balances/", views.MyLeaveBalancesView.as_view(), name="hr-me-leave-balances"),
    *router.urls,
]
