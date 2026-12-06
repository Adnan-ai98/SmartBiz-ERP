"""
Cross-tenant isolation harness (defence layer 6).

Every URL whose view is tenant-scoped MUST be listed in ``TENANT_ENDPOINTS``,
with a factory that creates one object of that endpoint's kind in a given
organization (or ``None`` for list/singleton endpoints). The test suite
fails if a new tenant endpoint is added without an entry here, so no endpoint
can skip the isolation checks. Later phases add their endpoints to this map.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from apps.organizations.models import Invitation, Membership, Role
from tests.factories import UserFactory


def _member(org: Any) -> Any:
    return Membership.objects.create(user=UserFactory(), organization=org).pk


def _role(org: Any) -> Any:
    return Role.objects.create(organization=org, name=f"Custom {Role.objects.count()}").pk


def _invitation(org: Any) -> Any:
    import datetime as dt

    from django.utils import timezone

    return Invitation.objects.create(
        organization=org,
        email=f"i{Invitation.objects.count()}@example.test",
        token_hash=f"{Invitation.objects.count():064d}",
        expires_at=timezone.now() + dt.timedelta(days=7),
    ).pk


def _audit(org: Any) -> Any:
    from apps.audit.services import record

    return record(organization=org, actor=None, action="test.event", entity_type="test").pk


# ---------------------------------------------------------------- Phase 3 modules
def _seq() -> int:
    from apps.audit.models import AuditLog

    return AuditLog.objects.count() + Membership.objects.count() + _COUNTER.__next__()


_COUNTER = iter(range(1, 1_000_000))


def _account(org: Any) -> Any:
    from apps.finance.models import Account

    return Account.objects.filter(organization=org).first().pk  # type: ignore[union-attr]


def _fiscal_year(org: Any) -> Any:
    from apps.finance.models import FiscalYear

    return FiscalYear.objects.filter(organization=org).first().pk  # type: ignore[union-attr]


def _period(org: Any) -> Any:
    from apps.finance.models import AccountingPeriod

    return AccountingPeriod.objects.filter(organization=org).first().pk  # type: ignore[union-attr]


def _draft_entry(org: Any) -> Any:
    import datetime as dt

    from apps.finance.models import Journal, JournalEntry

    return JournalEntry.objects.create(
        organization=org,
        journal=Journal.objects.get(organization=org, code="GEN"),
        entry_date=dt.date.today(),
        memo="draft",
    ).pk


def _tax_rate(org: Any) -> Any:
    from apps.finance.models import TaxRate

    return TaxRate.objects.create(organization=org, name=f"Rate {_seq()}", rate=5).pk


def _payment_method(org: Any) -> Any:
    from apps.finance.models import PaymentMethod

    return PaymentMethod.objects.filter(organization=org).first().pk  # type: ignore[union-attr]


def _category(org: Any) -> Any:
    from apps.inventory.models import ProductCategory

    return ProductCategory.objects.create(organization=org, name=f"Category {_seq()}").pk


def _unit(org: Any) -> Any:
    from apps.inventory.models import UnitOfMeasure

    return UnitOfMeasure.objects.create(organization=org, code=f"u{_seq()}", name="Unit").pk


def make_product(org: Any, **kw: Any) -> Any:
    from apps.inventory.models import Product, UnitOfMeasure

    return Product.objects.create(
        organization=org,
        sku=kw.pop("sku", f"SKU-{_seq()}"),
        name=kw.pop("name", "Widget"),
        uom=UnitOfMeasure.objects.filter(organization=org).first(),
        **kw,
    )


def _product(org: Any) -> Any:
    return make_product(org).pk


def _warehouse(org: Any) -> Any:
    from apps.inventory.models import Warehouse

    return Warehouse.objects.filter(organization=org).first().pk  # type: ignore[union-attr]


def _stocked(org: Any) -> Any:
    """Product with opening stock in the default warehouse; returns the movement."""
    from django.db import transaction

    from apps.inventory.models import Warehouse
    from apps.inventory.services import _apply

    product = make_product(org)
    with transaction.atomic():
        return _apply(
            organization=org,
            actor=None,
            product=product,
            warehouse=Warehouse.objects.get(organization=org, is_default=True),
            movement_type="opening",
            quantity=5,
            unit_cost=10,
            movement_date=__import__("datetime").date.today(),
        )


def _movement(org: Any) -> Any:
    return _stocked(org).pk


def _stock_level(org: Any) -> Any:
    from apps.inventory.models import StockLevel

    mv = _stocked(org)
    return StockLevel.objects.get(product_id=mv.product_id, warehouse_id=mv.warehouse_id).pk


def _customer(org: Any) -> Any:
    from apps.crm.models import Customer

    n = _seq()
    return Customer.objects.create(organization=org, code=f"C{n}", name=f"Customer {n}").pk


def _contact(org: Any) -> Any:
    from apps.crm.models import Contact

    return Contact.objects.create(
        organization=org, customer_id=_customer(org), first_name="Sana"
    ).pk


def _lead(org: Any) -> Any:
    from apps.crm.models import Lead

    return Lead.objects.create(organization=org, title=f"Lead {_seq()}").pk


def _opportunity(org: Any) -> Any:
    from apps.crm.models import Opportunity

    return Opportunity.objects.create(organization=org, name="Deal", customer_id=_customer(org)).pk


def _activity(org: Any) -> Any:
    from apps.crm.models import Activity

    return Activity.objects.create(
        organization=org,
        activity_type="call",
        subject="Call",
        related_type="customer",
        related_id=_customer(org),
    ).pk


# ------------------------------------------------------------------ procurement
def _today() -> Any:
    return __import__("datetime").date.today()


def _supplier(org: Any) -> Any:
    from apps.procurement.models import Supplier

    n = _seq()
    return Supplier.objects.create(organization=org, code=f"S{n}", name=f"Supplier {n}").pk


def _purchase_order(org: Any) -> Any:
    from apps.procurement.models import PurchaseOrder

    return PurchaseOrder.objects.create(
        organization=org,
        supplier_id=_supplier(org),
        warehouse_id=_warehouse(org),
        order_date=_today(),
    ).pk


def _goods_receipt(org: Any) -> Any:
    from apps.procurement.models import GoodsReceipt

    return GoodsReceipt.objects.create(
        organization=org,
        purchase_order_id=_purchase_order(org),
        warehouse_id=_warehouse(org),
        receipt_date=_today(),
    ).pk


def _bill(org: Any) -> Any:
    from apps.procurement.models import SupplierBill

    return SupplierBill.objects.create(
        organization=org, supplier_id=_supplier(org), bill_date=_today()
    ).pk


def _supplier_payment(org: Any) -> Any:
    from apps.procurement.models import SupplierPayment

    return SupplierPayment.objects.create(
        organization=org,
        number=f"SPAY-{_seq()}",
        supplier_id=_supplier(org),
        payment_method_id=_payment_method(org),
        payment_date=_today(),
        amount=1,
    ).pk


# ------------------------------------------------------------------ sales
def _sales_order(org: Any) -> Any:
    from apps.sales.models import SalesOrder

    return SalesOrder.objects.create(
        organization=org,
        customer_id=_customer(org),
        warehouse_id=_warehouse(org),
        order_date=_today(),
    ).pk


def _quotation(org: Any) -> Any:
    from apps.sales.models import Quotation

    return Quotation.objects.create(
        organization=org, customer_id=_customer(org), quote_date=_today()
    ).pk


def _delivery(org: Any) -> Any:
    from apps.sales.models import Delivery

    return Delivery.objects.create(
        organization=org,
        sales_order_id=_sales_order(org),
        warehouse_id=_warehouse(org),
        delivery_date=_today(),
    ).pk


def _sales_return(org: Any) -> Any:
    from apps.sales.models import Delivery, SalesReturn

    d = Delivery.objects.get(pk=_delivery(org))
    return SalesReturn.objects.create(
        organization=org,
        sales_order_id=d.sales_order_id,
        delivery=d,
        warehouse_id=d.warehouse_id,
        return_date=_today(),
        reason="Damaged",
    ).pk


def _invoice(org: Any) -> Any:
    from apps.sales.models import CustomerInvoice

    return CustomerInvoice.objects.create(
        organization=org, customer_id=_customer(org), invoice_date=_today()
    ).pk


def _credit_note(org: Any) -> Any:
    from apps.sales.models import CreditNote, CustomerInvoice

    inv = CustomerInvoice.objects.get(pk=_invoice(org))
    return CreditNote.objects.create(
        organization=org,
        invoice=inv,
        customer_id=inv.customer_id,
        credit_date=_today(),
        reason="Price",
    ).pk


def _customer_payment(org: Any) -> Any:
    from apps.sales.models import CustomerPayment

    return CustomerPayment.objects.create(
        organization=org,
        number=f"RCT-{_seq()}",
        customer_id=_customer(org),
        payment_method_id=_payment_method(org),
        payment_date=_today(),
        amount=1,
    ).pk


Factory = Callable[[Any], Any] | None

# url name -> factory creating an object for detail routes (None: no pk in URL)


# ------------------------------------------------------------------ phase 5: purchase requests, HR
def _purchase_request(org: Any) -> Any:
    from apps.procurement.models import PurchaseRequest

    owner = Membership.objects.filter(organization=org, is_owner=True).first()
    return PurchaseRequest.objects.create(
        organization=org, number=f"PR-{_seq()}", requested_by=owner.user if owner else None
    ).pk


def _department(org: Any) -> Any:
    from apps.hr.models import Department

    return Department.objects.create(organization=org, name=f"Dept {_seq()}").pk


def _designation(org: Any) -> Any:
    from apps.hr.models import Designation

    return Designation.objects.create(organization=org, title=f"Title {_seq()}").pk


def _employee(org: Any) -> Any:
    from apps.hr.models import Employee

    n = _seq()
    return Employee.objects.create(
        organization=org, employee_code=f"E{n}", first_name=f"Emp{n}", date_of_joining=_today()
    ).pk


def _leave_type(org: Any) -> Any:
    from apps.hr.models import LeaveType

    return LeaveType.objects.create(organization=org, name=f"Leave {_seq()}").pk


def _leave_request(org: Any) -> Any:
    from apps.hr.models import LeaveRequest

    return LeaveRequest.objects.create(
        organization=org,
        employee_id=_employee(org),
        leave_type_id=_leave_type(org),
        start_date=_today(),
        end_date=_today(),
        days=1,
    ).pk


def _component(org: Any) -> Any:
    from apps.hr.models import SalaryComponent

    return SalaryComponent.objects.create(
        organization=org, name=f"Comp {_seq()}", component_type="earning", calc_type="fixed"
    ).pk


def _payroll_run(org: Any) -> Any:
    import datetime as dt

    from apps.hr.models import PayrollRun

    n = _seq()
    start = dt.date(2000 + n % 90, 1 + n % 12, 1)
    return PayrollRun.objects.create(organization=org, period_start=start, period_end=start).pk


def _payslip(org: Any) -> Any:
    from apps.hr.models import Payslip

    return Payslip.objects.create(
        organization=org,
        payroll_run_id=_payroll_run(org),
        employee_id=_employee(org),
        paid_days=1,
        period_days=30,
    ).pk


# ------------------------------------------------------------------ phase 6: automation, AI
def _webhook(org: Any) -> Any:
    from apps.automation import crypto
    from apps.automation.models import WebhookSubscription

    return WebhookSubscription.objects.create(
        organization=org,
        name=f"Hook {_seq()}",
        target_url="https://n8n.example.test/webhook",
        secret_encrypted=crypto.encrypt("s"),
        event_types=["*"],
        is_active=False,  # never actually called in these tests
    ).pk


def _outbox_event(org: Any) -> Any:
    from apps.automation.models import OutboxEvent

    return OutboxEvent.objects.create(organization=org, event_type="test.event", payload={}).pk


def _delivery_row(org: Any) -> Any:
    from apps.automation.models import WebhookDelivery

    return WebhookDelivery.objects.create(
        organization=org,
        event_id=_outbox_event(org),
        subscription_id=_webhook(org),
        status="dead",
    ).pk


def _api_key(org: Any) -> Any:
    from apps.automation.models import ApiKey

    n = _seq()
    return ApiKey.objects.create(
        organization=org,
        name=f"Key {n}",
        prefix=f"p{n:07d}",
        key_hash="0" * 64,
        signing_secret_encrypted="x",
    ).pk


def _inbound_event(org: Any) -> Any:
    from apps.automation.models import InboundEvent

    return InboundEvent.objects.create(
        organization=org, idempotency_key=f"k{_seq()}", action="callback"
    ).pk


def _conversation(org: Any) -> Any:
    from apps.ai_assistant.models import Conversation

    owner = Membership.objects.filter(organization=org, is_owner=True).first()
    return Conversation.objects.create(organization=org, user=owner.user, provider="fake").pk  # type: ignore[union-attr]


def _project(org: Any) -> Any:
    from apps.projects.models import Project

    return Project.objects.create(organization=org, code=f"P{_seq()}", name="Project").pk


def _task(org: Any) -> Any:
    from apps.projects.models import Task

    return Task.objects.create(organization=org, project_id=_project(org), title="Task").pk


def _time_entry(org: Any) -> Any:
    from apps.projects.models import Task, TimeEntry

    task = Task.objects.get(pk=_task(org))
    user = Membership.objects.filter(organization=org).first()
    return TimeEntry.objects.create(
        organization=org,
        task=task,
        user_id=user.user_id if user else UserFactory().pk,
        work_date=_today(),
        hours=1,
    ).pk


def _export(org: Any) -> Any:
    from apps.reports.models import ReportExport

    m = Membership.objects.filter(organization=org).order_by("-is_owner").first()
    user_id = m.user_id if m else UserFactory().pk
    return ReportExport.objects.create(
        organization=org, requested_by_id=user_id, report_key="sales_by_period"
    ).pk


def _report_names() -> dict[str, Factory]:
    from apps.reports.registry import REPORTS

    return {f"report-{r.slug}": None for r in REPORTS.values()}


TENANT_ENDPOINTS: dict[str, Factory] = {
    "organization": None,
    "auth-me-permissions": None,
    "admin-permissions": None,
    "admin-members-list": _member,
    "admin-members-detail": _member,
    "admin-members-set-roles": _member,
    "admin-members-deactivate": _member,
    "admin-members-reactivate": _member,
    "admin-invitations-list": _invitation,
    "admin-invitations-revoke": _invitation,
    "admin-roles-list": _role,
    "admin-roles-detail": _role,
    "admin-audit-logs-list": _audit,
    # finance
    "finance-accounts-list": _account,
    "finance-accounts-detail": _account,
    "finance-accounts-ledger": _account,
    "finance-fiscal-years-list": _fiscal_year,
    "finance-fiscal-years-ensure": None,
    "finance-periods-close": _period,
    "finance-periods-reopen": _period,
    "finance-journal-entries-list": _draft_entry,
    "finance-journal-entries-detail": _draft_entry,
    "finance-journal-entries-post": _draft_entry,
    "finance-journal-entries-reverse": _draft_entry,
    "finance-tax-rates-list": _tax_rate,
    "finance-tax-rates-detail": _tax_rate,
    "finance-payment-methods-list": _payment_method,
    "finance-payment-methods-detail": _payment_method,
    "finance-posting-config": None,
    "finance-trial-balance": None,
    "finance-inventory-reconciliation": None,
    # inventory
    "inventory-categories-list": _category,
    "inventory-categories-detail": _category,
    "inventory-units-list": _unit,
    "inventory-units-detail": _unit,
    "inventory-products-list": _product,
    "inventory-products-detail": _product,
    "inventory-products-archive": _product,
    "inventory-products-restore": _product,
    "inventory-products-stock": _product,
    "inventory-products-movements": _product,
    "inventory-warehouses-list": _warehouse,
    "inventory-warehouses-detail": _warehouse,
    "inventory-stock-levels-list": _stock_level,
    "inventory-movements-list": _movement,
    "inventory-movements-detail": _movement,
    "inventory-adjustments": None,
    "inventory-opening-stock": None,
    "inventory-transfers": None,
    "inventory-valuation": None,
    # crm
    "crm-customers-list": _customer,
    "crm-customers-detail": _customer,
    "crm-customers-archive": _customer,
    "crm-customers-restore": _customer,
    "crm-customers-summary": _customer,
    "crm-customers-contacts": _customer,
    "crm-contacts-list": _contact,
    "crm-contacts-detail": _contact,
    "crm-leads-list": _lead,
    "crm-leads-detail": _lead,
    "crm-leads-convert": _lead,
    "crm-opportunities-list": _opportunity,
    "crm-opportunities-detail": _opportunity,
    "crm-opportunities-mark-won": _opportunity,
    "crm-opportunities-mark-lost": _opportunity,
    "crm-activities-list": _activity,
    "crm-activities-detail": _activity,
    # procurement
    "procurement-suppliers-list": _supplier,
    "procurement-suppliers-detail": _supplier,
    "procurement-suppliers-archive": _supplier,
    "procurement-suppliers-restore": _supplier,
    "procurement-orders-list": _purchase_order,
    "procurement-orders-detail": _purchase_order,
    "procurement-orders-confirm": _purchase_order,
    "procurement-orders-cancel": _purchase_order,
    "procurement-orders-receive": _purchase_order,
    "procurement-orders-create-bill": _purchase_order,
    "procurement-receipts-list": _goods_receipt,
    "procurement-receipts-detail": _goods_receipt,
    "procurement-bills-list": _bill,
    "procurement-bills-detail": _bill,
    "procurement-bills-post-bill": _bill,
    "procurement-bills-approve-variance": _bill,
    "procurement-bills-reject-variance": _bill,
    "procurement-payments-list": _supplier_payment,
    "procurement-payments-detail": _supplier_payment,
    "procurement-payables-reconciliation": None,
    # sales
    "reports-catalog": None,
    "dashboard-kpis": None,
    "chart-sales-trend": None,
    "chart-top-products": None,
    "chart-receivables-aging": None,
    "chart-expenses-by-category": None,
    "reports-daily-summaries": None,
    "report-exports-list": _export,
    "report-exports-detail": _export,
    **_report_names(),
    "projects-list": _project,
    "projects-people": None,
    "projects-detail": _project,
    "projects-members": _project,
    "projects-tasks": _project,
    "project-tasks-list": _task,
    "project-tasks-detail": _task,
    "project-tasks-move": _task,
    "time-entries-list": _time_entry,
    "time-entries-detail": _time_entry,
    "sales-quotations-list": _quotation,
    "sales-quotations-detail": _quotation,
    "sales-quotations-send": _quotation,
    "sales-quotations-accept": _quotation,
    "sales-quotations-reject": _quotation,
    "sales-orders-list": _sales_order,
    "sales-orders-detail": _sales_order,
    "sales-orders-confirm": _sales_order,
    "sales-orders-cancel": _sales_order,
    "sales-orders-deliver": _sales_order,
    "sales-orders-create-invoice": _sales_order,
    "sales-deliveries-list": _delivery,
    "sales-deliveries-detail": _delivery,
    "sales-deliveries-return-goods": _delivery,
    "sales-returns-list": _sales_return,
    "sales-returns-detail": _sales_return,
    "sales-invoices-list": _invoice,
    "sales-invoices-detail": _invoice,
    "sales-invoices-post-invoice": _invoice,
    "sales-invoices-credit": _invoice,
    "sales-credit-notes-list": _credit_note,
    "sales-credit-notes-detail": _credit_note,
    "sales-payments-list": _customer_payment,
    "sales-payments-detail": _customer_payment,
    "sales-receivables-reconciliation": None,
    "sales-summary": None,
    # phase 5: finance reports
    "finance-profit-and-loss": None,
    "finance-balance-sheet": None,
    "finance-ar-aging": None,
    "finance-ap-aging": None,
    # purchase requests
    "procurement-purchase-requests-list": _purchase_request,
    "procurement-purchase-requests-detail": _purchase_request,
    "procurement-purchase-requests-submit": _purchase_request,
    "procurement-purchase-requests-approve": _purchase_request,
    "procurement-purchase-requests-reject": _purchase_request,
    "procurement-purchase-requests-create-order": None,
    # hr
    "hr-departments-list": _department,
    "hr-departments-detail": _department,
    "hr-designations-list": _designation,
    "hr-designations-detail": _designation,
    "hr-employees-list": _employee,
    "hr-employees-detail": _employee,
    "hr-employees-offboard": _employee,
    "hr-employees-leave-balances": _employee,
    "hr-employees-salary-structures": _employee,
    "hr-leave-types-list": _leave_type,
    "hr-leave-types-detail": _leave_type,
    "hr-leave-requests-list": _leave_request,
    "hr-leave-requests-detail": _leave_request,
    "hr-leave-requests-approve": _leave_request,
    "hr-leave-requests-reject": _leave_request,
    "hr-leave-requests-cancel": _leave_request,
    "hr-salary-components-list": _component,
    "hr-salary-components-detail": _component,
    "hr-payroll-runs-list": _payroll_run,
    "hr-payroll-runs-detail": _payroll_run,
    "hr-payroll-runs-compute": _payroll_run,
    "hr-payroll-runs-approve": _payroll_run,
    "hr-payroll-runs-reopen": _payroll_run,
    "hr-payroll-runs-post-run": _payroll_run,
    "hr-payroll-runs-pay": _payroll_run,
    "hr-payslips-list": _payslip,
    "hr-payslips-detail": _payslip,
    "hr-me": None,
    "hr-me-payslips": None,
    "hr-me-payslip": _payslip,
    "hr-me-leave-requests": None,
    "hr-me-leave-balances": None,
    # phase 6: automation
    "automation-webhooks-list": _webhook,
    "automation-webhooks-detail": _webhook,
    "automation-webhooks-test": _webhook,
    "automation-webhooks-rotate-secret": _webhook,
    "automation-events-list": _outbox_event,
    "automation-events-detail": _outbox_event,
    "automation-deliveries-list": _delivery_row,
    "automation-deliveries-detail": _delivery_row,
    "automation-deliveries-retry": _delivery_row,
    "automation-api-keys-list": _api_key,
    "automation-api-keys-detail": _api_key,
    "automation-api-keys-revoke": _api_key,
    "automation-inbound-events-list": _inbound_event,
    "automation-inbound-events-detail": _inbound_event,
    "automation-event-types": None,
    # ai
    "ai-conversations-list": _conversation,
    "ai-conversations-detail": _conversation,
    "ai-conversations-messages": _conversation,
    "ai-tools": None,
    "ai-usage": None,
}
