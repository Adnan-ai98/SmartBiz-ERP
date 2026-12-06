from apps.organizations.permissions import register

MANAGE_ORG_STRUCTURE = "hr.manage_org_structure"
VIEW_EMPLOYEE = "hr.view_employee"
MANAGE_EMPLOYEE = "hr.manage_employee"
MANAGE_LEAVE = "hr.manage_leave"  # leave types, and requests on behalf of employees
VIEW_LEAVE = "hr.view_leave"
APPROVE_LEAVE = "hr.approve_leave"
VIEW_SALARY = "hr.view_salary"  # salary structures, payroll runs, everyone's payslips
MANAGE_PAYROLL = "hr.manage_payroll"
APPROVE_PAYROLL = "hr.approve_payroll"

register(
    "hr",
    {
        MANAGE_ORG_STRUCTURE: "Manage departments and designations",
        VIEW_EMPLOYEE: "View employees",
        MANAGE_EMPLOYEE: "Create, edit and offboard employees",
        MANAGE_LEAVE: "Manage leave types and record leave for employees",
        VIEW_LEAVE: "View all leave requests and balances",
        APPROVE_LEAVE: "Approve or reject any leave request",
        VIEW_SALARY: "View salary structures, payroll runs and all payslips",
        MANAGE_PAYROLL: "Manage salary components and structures; compute, post and pay payroll",
        APPROVE_PAYROLL: "Approve computed payroll runs",
    },
)
