"""
Deterministic forecasting (AI_AND_N8N_INTEGRATION §A6). Plain Python, no NumPy.

- ``holt``: Holt's linear exponential smoothing (level + trend). Smoothing
  parameters are picked by a small grid search minimising one-step-ahead error.
- fewer than 8 points: a moving average instead.
- every forecast reports a backtest MAE (and MAPE when meaningful) and a range
  of +/- 1.5 x MAE, so the assistant can say how reliable it is.

The language model only explains these numbers; it never computes them.
"""

from __future__ import annotations

import datetime as dt
import math
from decimal import ROUND_CEILING, Decimal
from typing import TYPE_CHECKING, Any

from apps.core.money import ZERO
from apps.inventory import selectors as stock
from apps.procurement import selectors as buying
from apps.sales import selectors as selling

if TYPE_CHECKING:
    from apps.organizations.models import Organization

MIN_POINTS = 4
HOLT_MIN_POINTS = 8
GRID = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9]


def holt_fit(series: list[float], alpha: float, beta: float) -> tuple[float, float, list[float]]:
    """Returns final level, trend and the one-step-ahead fitted values."""
    level, trend = series[0], series[1] - series[0]
    fitted = [series[0]]
    for y in series[1:]:
        fitted.append(level + trend)
        prev = level
        level = alpha * y + (1 - alpha) * (level + trend)
        trend = beta * (level - prev) + (1 - beta) * trend
    return level, trend, fitted


def holt_forecast(series: list[float], horizon: int) -> dict[str, Any]:
    best: tuple[float, float, float] | None = None
    for a in GRID:
        for b in GRID:
            _, _, fitted = holt_fit(series, a, b)
            sse = sum((y - f) ** 2 for y, f in zip(series[2:], fitted[2:], strict=True))
            if best is None or sse < best[0]:
                best = (sse, a, b)
    assert best is not None
    _, alpha, beta = best
    level, trend, fitted = holt_fit(series, alpha, beta)
    points = [max(level + (h + 1) * trend, 0.0) for h in range(horizon)]
    errors = [abs(y - f) for y, f in zip(series[2:], fitted[2:], strict=True)]
    return {
        "method": "holt",
        "alpha": alpha,
        "beta": beta,
        "points": points,
        "errors": errors,
        "actuals": series[2:],
    }


def moving_average_forecast(series: list[float], horizon: int, window: int = 3) -> dict[str, Any]:
    w = min(window, len(series))
    errors, actuals = [], []
    for i in range(w, len(series)):
        pred = sum(series[i - w : i]) / w
        errors.append(abs(series[i] - pred))
        actuals.append(series[i])
    avg = sum(series[-w:]) / w
    return {
        "method": "moving_average",
        "window": w,
        "points": [avg] * horizon,
        "errors": errors,
        "actuals": actuals,
    }


def forecast(series: list[float], horizon: int) -> dict[str, Any]:
    """Pick the method by history length; attach MAE/MAPE and a simple range."""
    if len(series) < MIN_POINTS:
        return {
            "status": "insufficient_history",
            "points_available": len(series),
            "points_needed": MIN_POINTS,
        }
    out = (
        holt_forecast(series, horizon)
        if len(series) >= HOLT_MIN_POINTS
        else (moving_average_forecast(series, horizon))
    )
    errors, actuals = out.pop("errors"), out.pop("actuals")
    mae = sum(errors) / len(errors) if errors else 0.0
    nonzero = [(e, a) for e, a in zip(errors, actuals, strict=True) if a]
    mape = (sum(e / abs(a) for e, a in nonzero) / len(nonzero) * 100) if nonzero else None
    k = 1.5
    return {
        "status": "ok",
        **out,
        "mae": round(mae, 2),
        "mape_percent": round(mape, 1) if mape is not None and math.isfinite(mape) else None,
        "forecast": [
            {
                "step": i + 1,
                "value": round(p, 2),
                "low": round(max(p - k * mae, 0), 2),
                "high": round(p + k * mae, 2),
            }
            for i, p in enumerate(out["points"])
        ],
    }


def _dec(x: float) -> Decimal:
    return Decimal(str(round(x, 2)))


def sales_forecast(
    organization: Organization,
    today: dt.date,
    *,
    horizon: int = 4,
    grain: str = "week",
    history_periods: int = 26,
) -> dict[str, Any]:
    """Revenue forecast from posted invoices (complete periods only)."""
    current = selling.period_start(today, grain)
    start = current
    for _ in range(history_periods):
        start = selling.period_start(start - dt.timedelta(days=1), grain)
    rows = selling.revenue_series(organization, start, current - dt.timedelta(days=1), grain=grain)
    # Skip leading empty periods (before the business started using SmartBiz).
    while rows and not rows[0]["revenue"]:
        rows.pop(0)
    series = [float(r["revenue"]) for r in rows]
    result = forecast(series, horizon)
    periods = []
    p = current
    for _ in range(horizon):
        periods.append(p)
        p = selling.next_period(p, grain)
    if result["status"] == "ok":
        for row, period in zip(result["forecast"], periods, strict=True):
            row["period"] = period
            for k in ("value", "low", "high"):
                row[k] = _dec(row[k])
        result.pop("points", None)
        result["mae"] = _dec(result["mae"])
    return {
        "grain": grain,
        "history": [{"period": r["period"], "revenue": r["revenue"]} for r in rows[-12:]],
        **result,
    }


def reorder_recommendations(
    organization: Organization,
    today: dt.date,
    *,
    lookback_days: int = 56,
    lead_time_days: int = 7,
    safety_days: int = 7,
    limit: int = 20,
) -> dict[str, Any]:
    """suggested = avg_daily_demand x (lead time + safety days) - (on hand + on order),
    rounded up to the product's reorder quantity. Lead time defaults to 7 days
    (supplier/product lead times aren't stored yet)."""
    date_from = today - dt.timedelta(days=lookback_days)
    on_order = buying.on_order_quantities(organization)
    recs = []
    for item in stock.stock_status(organization, limit=500):
        demand = selling.product_demand(organization, item["product_id"], date_from, today)
        daily = demand / lookback_days
        need = daily * (lead_time_days + safety_days)
        available = item["on_hand"] + on_order.get(item["product_id"], ZERO)
        shortfall = need - available
        below = item["below_reorder"]
        if shortfall <= 0 and not below:
            continue
        product_reorder_qty = _reorder_qty(organization, item["product_id"])
        qty = max(shortfall, ZERO)
        if below and qty == 0:
            qty = product_reorder_qty or Decimal(1)
        if product_reorder_qty > 0:
            qty = (qty / product_reorder_qty).to_integral_value(ROUND_CEILING) * product_reorder_qty
        else:
            qty = qty.to_integral_value(ROUND_CEILING)
        recs.append(
            {
                "sku": item["sku"],
                "name": item["name"],
                "on_hand": item["on_hand"],
                "on_order": on_order.get(item["product_id"], ZERO),
                "avg_daily_demand": daily.quantize(Decimal("0.01")),
                "below_reorder_level": below,
                "suggested_quantity": qty,
            }
        )
    recs.sort(key=lambda r: (not r["below_reorder_level"], -r["avg_daily_demand"]))
    return {
        "lookback_days": lookback_days,
        "lead_time_days": lead_time_days,
        "safety_days": safety_days,
        "recommendations": recs[:limit],
    }


def _reorder_qty(organization: Organization, product_id: str) -> Decimal:
    from apps.inventory.models import Product

    p = (
        Product.objects.filter(organization=organization, pk=product_id)
        .only("reorder_quantity")
        .first()
    )
    return p.reorder_quantity if p else ZERO
