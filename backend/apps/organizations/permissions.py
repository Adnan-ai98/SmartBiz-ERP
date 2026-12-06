"""
Permission registry and the admin module's permission codes.

Every app declares its codes in its own ``permissions.py`` by calling
``register(module, {...})`` at import time (AppConfig.ready imports it).
``sync_permissions`` copies the registry into the Permission table and keeps
the system roles up to date, so adding a module never needs a manual step.

Default roles are described with patterns ("finance.*", "*.view_*") instead of
fixed lists. When Phase 3 registers ``inventory.view_product``, the Viewer role
picks it up automatically on the next sync.
"""

from __future__ import annotations

import fnmatch
from dataclasses import dataclass, field

_REGISTRY: dict[str, tuple[str, str]] = {}  # code -> (module, description)


def register(module: str, codes: dict[str, str]) -> None:
    for code, description in codes.items():
        if not code.startswith(f"{module}."):
            raise ValueError(f"Permission {code!r} must start with '{module}.'")
        _REGISTRY[code] = (module, description)


def all_codes() -> dict[str, tuple[str, str]]:
    return dict(_REGISTRY)


@dataclass(frozen=True)
class RoleTemplate:
    key: str
    name: str
    description: str
    include: tuple[str, ...]
    exclude: tuple[str, ...] = field(default_factory=tuple)

    def resolve(self, codes: list[str] | None = None) -> set[str]:
        codes = codes if codes is not None else list(_REGISTRY)
        chosen = {c for c in codes if any(fnmatch.fnmatchcase(c, p) for p in self.include)}
        return {c for c in chosen if not any(fnmatch.fnmatchcase(c, p) for p in self.exclude)}


# Sensitive data that broad "view everything" roles must not see.
SENSITIVE = ("hr.view_salary*", "hr.view_payroll*", "hr.manage_*", "admin.view_audit_log")

DEFAULT_ROLES: tuple[RoleTemplate, ...] = (
    RoleTemplate(
        "admin",
        "Admin",
        "Manages users, roles and organization settings.",
        ("admin.*", "*.view_*", "automation.*", "ai.*"),
        ("hr.view_salary*", "hr.view_payroll*"),
    ),
    RoleTemplate(
        "accountant",
        "Accountant",
        "Ledger, payments, tax and financial reports.",
        (
            "finance.*",
            "sales.view_*",
            "sales.manage_invoice",
            "sales.post_invoice",
            "sales.record_payment",
            "sales.manage_credit_note",
            "procurement.view_*",
            "procurement.manage_bill",
            "procurement.post_bill",
            "procurement.record_payment",
            "procurement.approve_price_variance",
            "inventory.view_*",
            "reports.*",
            "crm.view_*",
            "ai.use_assistant",
        ),
    ),
    RoleTemplate(
        "sales_manager",
        "Sales Manager",
        "Full sales and CRM, read stock.",
        (
            "sales.*",
            "crm.*",
            "inventory.view_*",
            "reports.view_*",
            "finance.view_receivables",
            "ai.use_assistant",
        ),
    ),
    RoleTemplate(
        "sales_rep",
        "Sales Rep",
        "Works own leads, quotations and orders.",
        (
            "crm.*",
            "sales.view_*",
            "sales.create_order",
            "inventory.view_*",
            "ai.use_assistant",
        ),
        # Reps work their own leads and opportunities only.
        ("crm.view_all_records",),
    ),
    RoleTemplate(
        "purchasing_officer",
        "Purchasing Officer",
        "Suppliers, purchase orders, receipts.",
        ("procurement.*", "inventory.view_*", "finance.view_payables", "ai.use_assistant"),
        # Separation of duties: the people who raise bills don't approve their price variances.
        ("procurement.approve_price_variance",),
    ),
    RoleTemplate(
        "inventory_manager",
        "Inventory Manager",
        "Products, warehouses and stock.",
        (
            "inventory.*",
            "procurement.view_*",
            "procurement.receive_goods",
            "sales.view_*",
            "sales.deliver_order",
            "procurement.create_purchase_request",
            "ai.use_assistant",
            "sales.manage_return",
        ),
    ),
    RoleTemplate("hr_manager", "HR Manager", "Employees, leave and payroll.", ("hr.*",)),
    RoleTemplate(
        "project_manager",
        "Project Manager",
        "Projects, tasks and time.",
        ("projects.*", "crm.view_*"),
    ),
    RoleTemplate(
        "employee",
        "Employee",
        "Self-service: own payslips, leave and time.",
        (
            "hr.view_own_*",
            "hr.request_leave",
            "projects.view_*",
            "projects.log_time",
            "procurement.create_purchase_request",
        ),
        ("projects.view_all_time",),  # employees see only their own time
    ),
    RoleTemplate(
        "viewer",
        "Viewer",
        "Read-only access to business data.",
        ("*.view_*",),
        (*SENSITIVE, "admin.*", "hr.view_own_*", "automation.*", "ai.*"),
    ),
)


ADMIN_VIEW_ORGANIZATION = "admin.view_organization"
ADMIN_MANAGE_ORGANIZATION = "admin.manage_organization"
ADMIN_VIEW_MEMBERS = "admin.view_members"
ADMIN_MANAGE_MEMBERS = "admin.manage_members"
ADMIN_MANAGE_ROLES = "admin.manage_roles"
ADMIN_VIEW_AUDIT_LOG = "admin.view_audit_log"

register(
    "admin",
    {
        ADMIN_VIEW_ORGANIZATION: "View organization settings",
        ADMIN_MANAGE_ORGANIZATION: "Change organization settings",
        ADMIN_VIEW_MEMBERS: "View members",
        ADMIN_MANAGE_MEMBERS: "Invite, change and deactivate members",
        ADMIN_MANAGE_ROLES: "Create and edit roles",
        ADMIN_VIEW_AUDIT_LOG: "View the audit log",
    },
)
