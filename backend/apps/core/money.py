"""
Money and quantity helpers.

Rules (DATABASE_SCHEMA §1, CODING_STANDARDS §3.8):
- Never use float for money. Always Decimal, built from str or int.
- Amounts are stored with 2 decimals, unit prices / costs / quantities with 4,
  rates with 4.
- Rounding is ROUND_HALF_UP at line level; document totals are the sum of the
  already-rounded lines (so the printed lines always add up to the total).
"""

from __future__ import annotations

from collections.abc import Iterable
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

MONEY_PLACES = Decimal("0.01")
UNIT_PLACES = Decimal("0.0001")  # unit price, unit cost, quantity
RATE_PLACES = Decimal("0.0001")
ZERO = Decimal("0.00")

# DB column shapes, reused by model fields so they never drift.
MONEY_MAX_DIGITS, MONEY_DECIMALS = 18, 2
UNIT_MAX_DIGITS, UNIT_DECIMALS = 18, 4
RATE_MAX_DIGITS, RATE_DECIMALS = 7, 4


def to_decimal(value: Decimal | int | str) -> Decimal:
    """Convert to Decimal, refusing floats (they cannot represent 0.1 exactly)."""
    if isinstance(value, float):
        raise TypeError("Floats are not allowed for money; pass a str or Decimal.")
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(value)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"Not a valid decimal: {value!r}") from exc


def quantize_money(value: Decimal | int | str) -> Decimal:
    return to_decimal(value).quantize(MONEY_PLACES, rounding=ROUND_HALF_UP)


def quantize_unit(value: Decimal | int | str) -> Decimal:
    return to_decimal(value).quantize(UNIT_PLACES, rounding=ROUND_HALF_UP)


def quantize_rate(value: Decimal | int | str) -> Decimal:
    return to_decimal(value).quantize(RATE_PLACES, rounding=ROUND_HALF_UP)


def line_total(quantity: Decimal | str, unit_price: Decimal | str) -> Decimal:
    """quantity x unit price, rounded once to 2 decimals."""
    return quantize_money(to_decimal(quantity) * to_decimal(unit_price))


def percent_of(amount: Decimal | str, rate_percent: Decimal | str) -> Decimal:
    """e.g. tax: percent_of("1000.00", "18") -> Decimal("180.00")."""
    return quantize_money(to_decimal(amount) * to_decimal(rate_percent) / Decimal(100))


def sum_money(values: Iterable[Decimal]) -> Decimal:
    """Sum already-rounded amounts. Returns 0.00 for an empty iterable."""
    total = ZERO
    for v in values:
        total += quantize_money(v)
    return total


def allocate(total: Decimal | str, weights: list[Decimal]) -> list[Decimal]:
    """Split ``total`` across ``weights`` so the parts add up exactly to total.

    Used later for things like spreading a discount or a price variance over
    lines. Rounding leftovers (the "lost cent") go to the largest share.
    """
    total_d = quantize_money(total)
    weight_sum = sum(weights, Decimal(0))
    if not weights or weight_sum == 0:
        raise ValueError("Weights must be non-empty and sum to a non-zero value.")
    parts = [quantize_money(total_d * w / weight_sum) for w in weights]
    diff = total_d - sum(parts, Decimal(0))
    if diff:
        idx = max(range(len(weights)), key=lambda i: weights[i])
        parts[idx] += diff
    return parts
