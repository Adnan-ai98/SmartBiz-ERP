"""
Tool registry (AI_AND_N8N_INTEGRATION §A4). Every tool declares its name,
description, argument schema, required permissions and handler.

Rules enforced here:
1. organization and user come from ``ToolContext`` (the request), never from arguments;
2. tools reuse the same selectors as the REST API, so numbers match the screens;
3. arguments are validated strictly; invalid input becomes an error for the model;
4. results are bounded (top N rows), money as strings, no internal ids or
   sensitive fields;
5. read-only (decision D10);
6. only permitted tools are offered, and permissions are re-checked on execution.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from rest_framework import serializers

from apps.audit.services import _jsonable
from apps.finance import selectors as ledger
from apps.inventory import selectors as stock
from apps.procurement import selectors as buying
from apps.sales import selectors as selling

from . import forecasting
from .llm import ToolSchema

PERIODS = (
    "today",
    "yesterday",
    "this_week",
    "last_week",
    "this_month",
    "last_month",
    "last_30_days",
    "last_90_days",
    "this_year",
)


@dataclass
class ToolContext:
    organization: Any
    user: Any
    permissions: frozenset[str]
    today: dt.date


@dataclass
class ToolResult:
    data: dict[str, Any]
    source: str


@dataclass
class Tool:
    name: str
    description: str
    args: type[serializers.Serializer]
    permissions: tuple[str, ...]
    handler: Callable[[ToolContext, dict[str, Any]], ToolResult]

    def allowed(self, perms: frozenset[str]) -> bool:
        return all(p in perms for p in self.permissions)

    def schema(self) -> ToolSchema:
        return ToolSchema(self.name, self.description, json_schema(self.args()))


REGISTRY: dict[str, Tool] = {}


def ai_tool(
    *, name: str, description: str, args: type[serializers.Serializer], permissions: tuple[str, ...]
) -> Callable[[Callable[[ToolContext, dict[str, Any]], ToolResult]], Any]:
    def wrap(fn: Callable[[ToolContext, dict[str, Any]], ToolResult]) -> Any:
        REGISTRY[name] = Tool(name, description, args, permissions, fn)
        return fn

    return wrap


def tools_for(perms: frozenset[str]) -> list[Tool]:
    return [t for t in REGISTRY.values() if t.allowed(perms)]


# ------------------------------------------------------------------ arguments
def json_schema(s: serializers.Serializer) -> dict[str, Any]:
    props: dict[str, Any] = {}
    required = []
    for name, f in s.fields.items():
        if isinstance(f, serializers.ChoiceField):
            p: dict[str, Any] = {"type": "string", "enum": list(f.choices)}
        elif isinstance(f, serializers.BooleanField):
            p = {"type": "boolean"}
        elif isinstance(f, serializers.IntegerField):
            p = {"type": "integer"}
            if f.min_value is not None:
                p["minimum"] = f.min_value
            if f.max_value is not None:
                p["maximum"] = f.max_value
        elif isinstance(f, serializers.DateField):
            p = {"type": "string", "format": "date"}
        else:
            p = {"type": "string"}
        if f.help_text:
            p["description"] = str(f.help_text)
        props[name] = p
        if f.required:
            required.append(name)
    return {"type": "object", "properties": props, "required": required}


class PeriodArgs(serializers.Serializer):
    period = serializers.ChoiceField(
        choices=PERIODS, required=False, help_text="Named period; ignored if from/to are given."
    )
    from_date = serializers.DateField(required=False)
    to_date = serializers.DateField(required=False)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        f, t = attrs.get("from_date"), attrs.get("to_date")
        if f and t and f > t:
            raise serializers.ValidationError("from_date must be on or before to_date.")
        if f and t and (t - f).days > 731:
            raise serializers.ValidationError("The range can be at most two years.")
        return attrs


class TopArgs(PeriodArgs):
    limit = serializers.IntegerField(min_value=1, max_value=20, required=False, default=5)


class TopProductArgs(TopArgs):
    by = serializers.ChoiceField(choices=("revenue", "quantity"), required=False, default="revenue")


class SalesSummaryArgs(PeriodArgs):
    compare_previous = serializers.BooleanField(required=False, default=True)


class SearchArgs(serializers.Serializer):
    search = serializers.CharField(
        max_length=100,
        required=False,
        allow_blank=True,
        help_text="Product SKU, name or category to filter by.",
    )


class NoArgs(serializers.Serializer):
    pass


class ForecastArgs(serializers.Serializer):
    horizon = serializers.IntegerField(min_value=1, max_value=12, required=False, default=4)
    grain = serializers.ChoiceField(choices=("week", "month"), required=False, default="week")


class ReorderArgs(serializers.Serializer):
    lead_time_days = serializers.IntegerField(min_value=0, max_value=180, required=False, default=7)
    safety_days = serializers.IntegerField(min_value=0, max_value=90, required=False, default=7)


def resolve_period(
    args: dict[str, Any], today: dt.date, default: str = "this_month"
) -> tuple[dt.date, dt.date]:
    if args.get("from_date") or args.get("to_date"):
        t = args.get("to_date") or today
        f = args.get("from_date") or t.replace(day=1)
        return f, t
    p = args.get("period") or default
    if p == "today":
        return today, today
    if p == "yesterday":
        y = today - dt.timedelta(days=1)
        return y, y
    if p == "this_week":
        return today - dt.timedelta(days=today.weekday()), today
    if p == "last_week":
        end = today - dt.timedelta(days=today.weekday() + 1)
        return end - dt.timedelta(days=6), end
    if p == "last_month":
        end = today.replace(day=1) - dt.timedelta(days=1)
        return end.replace(day=1), end
    if p == "last_30_days":
        return today - dt.timedelta(days=29), today
    if p == "last_90_days":
        return today - dt.timedelta(days=89), today
    if p == "this_year":
        return today.replace(month=1, day=1), today
    return today.replace(day=1), today


def _range_label(f: dt.date, t: dt.date) -> str:
    return f"{f.isoformat()} to {t.isoformat()}"


# ------------------------------------------------------------------ tools
@ai_tool(
    name="get_sales_summary",
    description="Revenue (before tax, net of credit notes), invoice and order counts, average "
    "invoice value, and the change versus the previous period of the same length.",
    args=SalesSummaryArgs,
    permissions=("sales.view_reports",),
)
def get_sales_summary(ctx: ToolContext, a: dict[str, Any]) -> ToolResult:
    f, t = resolve_period(a, ctx.today)
    data = selling.sales_summary(ctx.organization, f, t, compare_previous=a["compare_previous"])
    return ToolResult(data, f"Sales summary, {_range_label(f, t)}")


@ai_tool(
    name="get_top_products",
    description="Best-selling products by revenue or quantity for a period.",
    args=TopProductArgs,
    permissions=("sales.view_reports",),
)
def get_top_products(ctx: ToolContext, a: dict[str, Any]) -> ToolResult:
    f, t = resolve_period(a, ctx.today)
    rows = selling.top_products(ctx.organization, f, t, limit=a["limit"], by=a["by"])
    for r in rows:
        r.pop("product_id", None)
    return ToolResult({"from": f, "to": t, "products": rows}, f"Top products, {_range_label(f, t)}")


@ai_tool(
    name="get_top_customers",
    description="Customers with the highest invoiced revenue for a period.",
    args=TopArgs,
    permissions=("sales.view_reports",),
)
def get_top_customers(ctx: ToolContext, a: dict[str, Any]) -> ToolResult:
    f, t = resolve_period(a, ctx.today)
    rows = selling.top_customers(ctx.organization, f, t, limit=a["limit"])
    for r in rows:
        r.pop("customer_id", None)
    return ToolResult(
        {"from": f, "to": t, "customers": rows}, f"Top customers, {_range_label(f, t)}"
    )


@ai_tool(
    name="get_inventory_status",
    description="Stock on hand, value and reorder status for products (optionally filtered).",
    args=SearchArgs,
    permissions=("inventory.view_stock",),
)
def get_inventory_status(ctx: ToolContext, a: dict[str, Any]) -> ToolResult:
    rows = stock.stock_status(ctx.organization, search=a.get("search", ""), limit=20)
    if "inventory.view_valuation" not in ctx.permissions:
        for r in rows:
            r.pop("stock_value", None)
    for r in rows:
        r.pop("product_id", None)
    return ToolResult({"products": rows}, "Inventory status, today")


@ai_tool(
    name="get_low_stock_items",
    description="Products at or below their reorder level, per warehouse.",
    args=NoArgs,
    permissions=("inventory.view_stock",),
)
def get_low_stock_items(ctx: ToolContext, a: dict[str, Any]) -> ToolResult:
    rows = stock.low_stock_items(ctx.organization, limit=20)
    for r in rows:
        r.pop("product_id", None)
    return ToolResult({"count": len(rows), "items": rows}, "Low-stock items, today")


@ai_tool(
    name="get_reorder_recommendations",
    description="Suggested order quantities from the last 8 weeks of sales velocity, lead time "
    "and stock on hand/on order.",
    args=ReorderArgs,
    permissions=("inventory.view_stock", "sales.view_reports"),
)
def get_reorder_recommendations(ctx: ToolContext, a: dict[str, Any]) -> ToolResult:
    data = forecasting.reorder_recommendations(
        ctx.organization,
        ctx.today,
        lead_time_days=a["lead_time_days"],
        safety_days=a["safety_days"],
    )
    return ToolResult(data, "Reorder recommendations (last 8 weeks of sales)")


@ai_tool(
    name="get_receivables_summary",
    description="Money customers owe: total open, overdue buckets and the most overdue customers.",
    args=NoArgs,
    permissions=("finance.view_receivables",),
)
def get_receivables_summary(ctx: ToolContext, a: dict[str, Any]) -> ToolResult:
    aging = selling.ar_aging(ctx.organization, ctx.today)
    data = {
        "as_of": aging["as_of"],
        "totals": aging["totals"],
        "overdue_total": aging["overdue_total"],
        "top_customers": [
            {k: c[k] for k in ("name", "total", "1_30", "31_60", "61_90", "over_90")}
            for c in aging["customers"][:10]
        ],
    }
    return ToolResult(data, f"Receivables aging as of {ctx.today.isoformat()}")


@ai_tool(
    name="get_payables_summary",
    description="Money owed to suppliers: total open, overdue, and bills due in the next 14 days.",
    args=NoArgs,
    permissions=("finance.view_payables",),
)
def get_payables_summary(ctx: ToolContext, a: dict[str, Any]) -> ToolResult:
    data = buying.payables_due_soon(ctx.organization, ctx.today, days=14)
    data["due_soon"] = [
        {k: d[k] for k in ("number", "partner_name", "due_date", "open_amount")}
        for d in data["due_soon"][:10]
    ]
    data["top_suppliers"] = [
        {"name": s["name"], "total": s["total"]} for s in data["top_suppliers"]
    ]
    return ToolResult(data, f"Payables as of {ctx.today.isoformat()}")


@ai_tool(
    name="get_profit_and_loss",
    description="Income statement for a period: revenue, cost of sales, gross profit, operating "
    "expenses and net profit.",
    args=PeriodArgs,
    permissions=("finance.view_reports",),
)
def get_profit_and_loss(ctx: ToolContext, a: dict[str, Any]) -> ToolResult:
    f, t = resolve_period(a, ctx.today)
    pl = ledger.profit_and_loss(ctx.organization, f, t)

    def section(s: dict[str, Any]) -> dict[str, Any]:
        return {
            "total": s["total"],
            "accounts": [{"name": r["name"], "amount": r["amount"]} for r in s["rows"][:15]],
        }

    data = {
        "from": f,
        "to": t,
        "revenue": section(pl["revenue"]),
        "cost_of_sales": section(pl["cost_of_sales"]),
        "gross_profit": pl["gross_profit"],
        "operating_expenses": section(pl["operating_expenses"]),
        "net_profit": pl["net_profit"],
    }
    return ToolResult(data, f"Profit and loss, {_range_label(f, t)}")


@ai_tool(
    name="get_sales_forecast",
    description="Revenue forecast for the next weeks or months (Holt's exponential smoothing or "
    "moving average) with a backtest error (MAE) and a low/high range.",
    args=ForecastArgs,
    permissions=("sales.view_reports",),
)
def get_sales_forecast(ctx: ToolContext, a: dict[str, Any]) -> ToolResult:
    data = forecasting.sales_forecast(
        ctx.organization, ctx.today, horizon=a["horizon"], grain=a["grain"]
    )
    return ToolResult(data, f"Sales forecast, next {a['horizon']} {a['grain']}s")


@ai_tool(
    name="get_purchase_status",
    description="Open purchase orders (value, expected dates) and purchase requests waiting.",
    args=NoArgs,
    permissions=("procurement.view_order",),
)
def get_purchase_status(ctx: ToolContext, a: dict[str, Any]) -> ToolResult:
    return ToolResult(buying.purchase_status(ctx.organization), "Purchasing status, today")


# ------------------------------------------------------------------ execution
class ToolError(Exception):
    def __init__(self, status: str, message: str) -> None:
        self.status, self.message = status, message
        super().__init__(message)


def run_tool(ctx: ToolContext, name: str, arguments: dict[str, Any]) -> ToolResult:
    tool = REGISTRY.get(name)
    if tool is None:
        raise ToolError("error", f"Unknown tool {name!r}.")
    if not tool.allowed(ctx.permissions):  # re-check at execution time
        raise ToolError("denied", "You don't have permission for this data.")
    s = tool.args(data=arguments or {})
    if not s.is_valid():
        raise ToolError("error", f"Invalid arguments: {_jsonable(s.errors)}")
    result = tool.handler(ctx, dict(s.validated_data))
    return ToolResult(_jsonable(result.data), result.source)
