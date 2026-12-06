"""
Standard reports (RPT-01..03). Each report declares the permissions that let
someone run it (any one of them is enough, RPT-02), the parameters it takes and
a builder that returns columns + rows, so the same definition serves the JSON
API, CSV download and background export.

Builders only call the owning module's selectors: figures come from the same
code that drives the module screens, so a report can never disagree with them.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from django.db.models import Count, Q, Sum

from apps.core.exceptions import ValidationFailed
from apps.core.money import ZERO
from apps.finance import selectors as ledger
from apps.hr.models import PayrollRun, PayrollStatus
from apps.inventory import selectors as stock
from apps.inventory.models import StockMovement
from apps.organizations.services import local_today
from apps.procurement import selectors as buying
from apps.procurement.models import BillStatus, SupplierBill
from apps.sales import selectors as selling

if TYPE_CHECKING:
    from apps.organizations.models import Organization

Row = dict[str, Any]


@dataclass(frozen=True)
class Column:
    key: str
    label: str
    type: str = "text"  # text | money | number | date | percent


@dataclass
class ReportResult:
    columns: list[Column]
    rows: list[Row]
    totals: Row = field(default_factory=dict)
    meta: Row = field(default_factory=dict)


@dataclass(frozen=True)
class ReportDef:
    key: str
    title: str
    module: str
    description: str
    permissions: tuple[str, ...]  # any one is enough
    params: tuple[str, ...]  # from, to, as_of, grain, warehouse, product
    build: Callable[[Organization, dict[str, Any]], ReportResult]

    def allowed(self, perms: Iterable[str]) -> bool:
        granted = set(perms)
        return any(p in granted for p in self.permissions)

    @property
    def slug(self) -> str:
        return self.key.replace("_", "-")


# ------------------------------------------------------------------ parameters
def _date(raw: Any, name: str) -> dt.date | None:
    if raw in (None, ""):
        return None
    if isinstance(raw, dt.date):
        return raw
    try:
        return dt.date.fromisoformat(str(raw))
    except ValueError as exc:
        raise ValidationFailed(field_errors={name: ["Use the format YYYY-MM-DD."]}) from exc


def resolve_params(organization: Organization, report: ReportDef, raw: dict[str, Any]) -> Row:
    """Validated parameters with defaults: this month to date, as of today."""
    today = local_today(organization)
    out: Row = {}
    if "from" in report.params or "to" in report.params:
        d_from = _date(raw.get("from"), "from") or today.replace(day=1)
        d_to = _date(raw.get("to"), "to") or today
        if d_to < d_from:
            raise ValidationFailed(field_errors={"to": ["Must be on or after the start date."]})
        if (d_to - d_from).days > 366 * 5:
            raise ValidationFailed(field_errors={"from": ["Choose a range of at most five years."]})
        out["from"], out["to"] = d_from, d_to
    if "as_of" in report.params:
        out["as_of"] = _date(raw.get("as_of"), "as_of") or today
    if "grain" in report.params:
        grain = raw.get("grain") or "month"
        if grain not in ("day", "week", "month"):
            raise ValidationFailed(field_errors={"grain": ["Use day, week or month."]})
        out["grain"] = grain
    for k in ("warehouse", "product"):
        if k in report.params and raw.get(k):
            out[k] = str(raw[k])
    return out


def _sum(rows: list[Row], *keys: str) -> Row:
    return {k: sum((r[k] or ZERO for r in rows), ZERO) for k in keys}


# ------------------------------------------------------------------ sales
def sales_by_period(org: Organization, p: Row) -> ReportResult:
    series = selling.revenue_series(org, p["from"], p["to"], grain=p["grain"])
    rows = [{"period": r["period"], "revenue": r["revenue"]} for r in series]
    return ReportResult(
        [Column("period", "Period starting", "date"), Column("revenue", "Revenue (net)", "money")],
        rows,
        _sum(rows, "revenue"),
        {"note": "Posted invoices before tax, minus posted credit notes in the summary."},
    )


def sales_by_product(org: Organization, p: Row) -> ReportResult:
    rows = selling.top_products(org, p["from"], p["to"], limit=10_000)
    return ReportResult(
        [
            Column("sku", "SKU"),
            Column("name", "Product"),
            Column("quantity", "Quantity", "number"),
            Column("revenue", "Revenue (net)", "money"),
        ],
        [{k: r[k] for k in ("sku", "name", "quantity", "revenue")} for r in rows],
        _sum(rows, "revenue"),
    )


def sales_by_customer(org: Organization, p: Row) -> ReportResult:
    rows = selling.top_customers(org, p["from"], p["to"], limit=10_000)
    return ReportResult(
        [
            Column("name", "Customer"),
            Column("invoices", "Invoices", "number"),
            Column("revenue", "Revenue (net)", "money"),
        ],
        [{k: r[k] for k in ("name", "invoices", "revenue")} for r in rows],
        _sum(rows, "revenue"),
    )


# ------------------------------------------------------------------ inventory
def inventory_valuation(org: Organization, p: Row) -> ReportResult:
    v = stock.valuation(org, p["as_of"])
    rows = [
        {
            "sku": r["product__sku"],
            "name": r["product__name"],
            "warehouse": r["warehouse__code"],
            "quantity": r["quantity"],
            "value": r["value"],
            "average_cost": (r["value"] / r["quantity"]).quantize(Decimal("0.0001"))
            if r["quantity"]
            else ZERO,
        }
        for r in v["rows"]
    ]
    return ReportResult(
        [
            Column("sku", "SKU"),
            Column("name", "Product"),
            Column("warehouse", "Warehouse"),
            Column("quantity", "Quantity", "number"),
            Column("average_cost", "Average cost", "money"),
            Column("value", "Value", "money"),
        ],
        rows,
        {"value": v["total_value"]},
    )


def stock_ledger(org: Organization, p: Row) -> ReportResult:
    qs = (
        StockMovement.objects.filter(
            organization=org, movement_date__gte=p["from"], movement_date__lte=p["to"]
        )
        .select_related("product", "warehouse")
        .order_by("movement_date", "created_at")
    )
    if p.get("warehouse"):
        qs = qs.filter(warehouse_id=p["warehouse"])
    if p.get("product"):
        qs = qs.filter(product_id=p["product"])
    rows = [
        {
            "date": m.movement_date,
            "sku": m.product.sku,
            "warehouse": m.warehouse.code,
            "type": m.movement_type,
            "quantity": m.quantity,
            "unit_cost": m.unit_cost,
            "value": m.total_cost,
            "balance_after": m.balance_after,
            "value_after": m.value_after,
            "reason": m.reason or m.source_type,
        }
        for m in qs[:50_000]
    ]
    return ReportResult(
        [
            Column("date", "Date", "date"),
            Column("sku", "SKU"),
            Column("warehouse", "Warehouse"),
            Column("type", "Movement"),
            Column("quantity", "Quantity", "number"),
            Column("unit_cost", "Unit cost", "money"),
            Column("value", "Value change", "money"),
            Column("balance_after", "Balance", "number"),
            Column("value_after", "Value after", "money"),
            Column("reason", "Source"),
        ],
        rows,
        _sum(rows, "quantity", "value"),
    )


# ------------------------------------------------------------------ procurement
def purchases_by_supplier(org: Organization, p: Row) -> ReportResult:
    rows = list(
        SupplierBill.objects.filter(
            organization=org,
            status=BillStatus.POSTED,
            bill_date__gte=p["from"],
            bill_date__lte=p["to"],
        )
        .values("supplier__name")
        .annotate(
            bills=Count("id"),
            subtotal=Sum("subtotal"),
            tax=Sum("tax_total"),
            total=Sum("grand_total"),
            paid=Sum("amount_paid"),
        )
        .order_by("-total", "supplier__name")
    )
    out = [
        {
            "supplier": r["supplier__name"],
            "bills": r["bills"],
            "subtotal": r["subtotal"] or ZERO,
            "tax": r["tax"] or ZERO,
            "total": r["total"] or ZERO,
            "open": (r["total"] or ZERO) - (r["paid"] or ZERO),
        }
        for r in rows
    ]
    return ReportResult(
        [
            Column("supplier", "Supplier"),
            Column("bills", "Bills", "number"),
            Column("subtotal", "Before tax", "money"),
            Column("tax", "Tax", "money"),
            Column("total", "Total", "money"),
            Column("open", "Still to pay", "money"),
        ],
        out,
        _sum(out, "subtotal", "tax", "total", "open"),
    )


def ap_aging(org: Organization, p: Row) -> ReportResult:
    return _aging(buying.ap_aging(org, p["as_of"]), "suppliers", "Supplier")


def ar_aging(org: Organization, p: Row) -> ReportResult:
    return _aging(selling.ar_aging(org, p["as_of"]), "customers", "Customer")


def _aging(data: Row, key: str, label: str) -> ReportResult:
    labels = {
        "current": "Not due",
        "1_30": "1-30 days",
        "31_60": "31-60 days",
        "61_90": "61-90 days",
        "over_90": "Over 90 days",
    }
    cols = [Column("name", label)] + [Column(b, labels[b], "money") for b in data["buckets"]]
    rows = [{k: r[k] for k in ("name", *data["buckets"], "total")} for r in data[key]]
    return ReportResult(
        [*cols, Column("total", "Total", "money")],
        rows,
        {k: v for k, v in data["totals"].items()},
    )


# ------------------------------------------------------------------ finance
def trial_balance(org: Organization, p: Row) -> ReportResult:
    tb = ledger.trial_balance(org, p["as_of"])
    return ReportResult(
        [
            Column("code", "Account"),
            Column("name", "Name"),
            Column("debit", "Debit", "money"),
            Column("credit", "Credit", "money"),
        ],
        [{k: r[k] for k in ("code", "name", "debit", "credit")} for r in tb["rows"]],
        {"debit": tb["total_debit"], "credit": tb["total_credit"]},
        {"balanced": tb["balanced"]},
    )


def _section_rows(section_name: str, section: Row) -> list[Row]:
    return [
        {"section": section_name, "code": r["code"], "name": r["name"], "amount": r["amount"]}
        for r in section["rows"]
    ]


_STATEMENT_COLUMNS = [
    Column("section", "Section"),
    Column("code", "Account"),
    Column("name", "Name"),
    Column("amount", "Amount", "money"),
]


def profit_and_loss(org: Organization, p: Row) -> ReportResult:
    pl = ledger.profit_and_loss(org, p["from"], p["to"])
    rows = (
        _section_rows("Revenue", pl["revenue"])
        + _section_rows("Cost of sales", pl["cost_of_sales"])
        + _section_rows("Operating expenses", pl["operating_expenses"])
    )
    return ReportResult(
        _STATEMENT_COLUMNS,
        rows,
        {"gross_profit": pl["gross_profit"], "net_profit": pl["net_profit"]},
    )


def balance_sheet(org: Organization, p: Row) -> ReportResult:
    bs = ledger.balance_sheet(org, p["as_of"])
    rows = (
        _section_rows("Assets", bs["assets"])
        + _section_rows("Liabilities", bs["liabilities"])
        + _section_rows("Equity", bs["equity"])
    )
    return ReportResult(
        _STATEMENT_COLUMNS,
        rows,
        {
            "total_assets": bs["total_assets"],
            "total_liabilities_and_equity": bs["total_liabilities_and_equity"],
        },
        {"balanced": bs["balanced"]},
    )


# ------------------------------------------------------------------ payroll
def payroll_summary(org: Organization, p: Row) -> ReportResult:
    runs = (
        PayrollRun.objects.filter(
            organization=org, period_end__gte=p["from"], period_start__lte=p["to"]
        )
        .filter(~Q(status=PayrollStatus.DRAFT))
        .annotate(employees=Count("payslips"))
        .order_by("period_start")
    )
    rows = [
        {
            "period_start": r.period_start,
            "period_end": r.period_end,
            "status": r.status,
            "employees": r.employees,  # type: ignore[attr-defined]
            "gross": r.total_gross,
            "deductions": r.total_deductions,
            "net": r.total_net,
        }
        for r in runs
    ]
    return ReportResult(
        [
            Column("period_start", "From", "date"),
            Column("period_end", "To", "date"),
            Column("status", "Status"),
            Column("employees", "Employees", "number"),
            Column("gross", "Gross", "money"),
            Column("deductions", "Deductions", "money"),
            Column("net", "Net pay", "money"),
        ],
        rows,
        _sum(rows, "gross", "deductions", "net"),
    )


# ------------------------------------------------------------------ catalogue
RANGE = ("from", "to")
REPORTS: dict[str, ReportDef] = {
    r.key: r
    for r in (
        ReportDef(
            "sales_by_period",
            "Sales by period",
            "Sales",
            "Net revenue per day, week or month.",
            ("sales.view_reports",),
            (*RANGE, "grain"),
            sales_by_period,
        ),
        ReportDef(
            "sales_by_product",
            "Sales by product",
            "Sales",
            "Quantity and net revenue per product.",
            ("sales.view_reports",),
            RANGE,
            sales_by_product,
        ),
        ReportDef(
            "sales_by_customer",
            "Sales by customer",
            "Sales",
            "Invoices and net revenue per customer.",
            ("sales.view_reports",),
            RANGE,
            sales_by_customer,
        ),
        ReportDef(
            "inventory_valuation",
            "Inventory valuation",
            "Inventory",
            "Quantity and value per product and warehouse, from the stock ledger.",
            ("inventory.view_valuation",),
            ("as_of",),
            inventory_valuation,
        ),
        ReportDef(
            "stock_ledger",
            "Stock ledger",
            "Inventory",
            "Every stock movement with running balance and value.",
            ("inventory.view_valuation",),
            (*RANGE, "warehouse", "product"),
            stock_ledger,
        ),
        ReportDef(
            "purchases_by_supplier",
            "Purchases by supplier",
            "Procurement",
            "Posted supplier bills per supplier, with what is still to pay.",
            ("procurement.view_reports",),
            RANGE,
            purchases_by_supplier,
        ),
        ReportDef(
            "ar_aging",
            "Receivables aging",
            "Finance",
            "What customers owe, by days past due.",
            ("finance.view_receivables",),
            ("as_of",),
            ar_aging,
        ),
        ReportDef(
            "ap_aging",
            "Payables aging",
            "Finance",
            "What you owe suppliers, by days past due.",
            ("finance.view_payables",),
            ("as_of",),
            ap_aging,
        ),
        ReportDef(
            "trial_balance",
            "Trial balance",
            "Finance",
            "Debit and credit balance per account.",
            ("finance.view_reports",),
            ("as_of",),
            trial_balance,
        ),
        ReportDef(
            "profit_and_loss",
            "Profit and loss",
            "Finance",
            "Revenue, cost of sales and expenses for a period.",
            ("finance.view_reports",),
            RANGE,
            profit_and_loss,
        ),
        ReportDef(
            "balance_sheet",
            "Balance sheet",
            "Finance",
            "Assets, liabilities and equity on a date.",
            ("finance.view_reports",),
            ("as_of",),
            balance_sheet,
        ),
        ReportDef(
            "payroll_summary",
            "Payroll summary",
            "HR",
            "Computed, approved and posted payroll runs with totals.",
            ("hr.view_salary",),
            RANGE,
            payroll_summary,
        ),
    )
}


def run_report(organization: Organization, key: str, raw_params: dict[str, Any]) -> ReportResult:
    report = REPORTS[key]
    params = resolve_params(organization, report, raw_params)
    result = report.build(organization, params)
    result.meta = {**result.meta, "params": params}
    return result
