"""Demo amounts are written in PKR (the primary demo). ``--price-scale`` lets the same
seeders fill an organization in another currency, e.g. 0.01 turns 18,500 into 185.00."""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
from typing import Any

from django.core.management.base import CommandError

Scale = Callable[[Any], Decimal]


def add_price_scale(parser: Any) -> None:
    parser.add_argument(
        "--price-scale",
        default="1",
        help="Multiply every demo amount by this (default 1, PKR amounts as written).",
    )


def price_scaler(options: dict[str, Any]) -> Scale:
    try:
        k = Decimal(str(options.get("price_scale") or "1"))
    except ArithmeticError as exc:
        raise CommandError("--price-scale must be a number.") from exc
    if k <= 0:
        raise CommandError("--price-scale must be positive.")
    return lambda v: (Decimal(str(v)) * k).quantize(Decimal("0.01"))
