"""Shared field helpers for business documents (orders, invoices, bills...)."""

from __future__ import annotations

from typing import Any

from django.db import models

from .money import MONEY_DECIMALS, MONEY_MAX_DIGITS, UNIT_DECIMALS, UNIT_MAX_DIGITS


def money_field(**kw: Any) -> models.DecimalField:
    kw.setdefault("default", 0)
    return models.DecimalField(max_digits=MONEY_MAX_DIGITS, decimal_places=MONEY_DECIMALS, **kw)


def unit_field(**kw: Any) -> models.DecimalField:
    return models.DecimalField(max_digits=UNIT_MAX_DIGITS, decimal_places=UNIT_DECIMALS, **kw)


class PaymentStatus(models.TextChoices):
    UNPAID = "unpaid", "Unpaid"
    PARTIAL = "partial", "Partially paid"
    PAID = "paid", "Paid"


class FulfilmentStatus(models.TextChoices):
    NONE = "none", "Not started"
    PARTIAL = "partial", "Partial"
    FULL = "full", "Complete"


def line_amounts(quantity, unit_price, tax_percent):  # type: ignore[no-untyped-def]
    """Document rounding rule (SAL-07): per line, subtotal = round(qty x price, 2),
    tax = round(subtotal x rate / 100, 2), total = subtotal + tax. Half-up.
    Document totals are the sums of the rounded line amounts."""
    from .money import line_total, percent_of

    subtotal = line_total(quantity, unit_price)
    tax = percent_of(subtotal, tax_percent)
    return subtotal, tax, subtotal + tax


def payment_status(grand_total, settled, paid):  # type: ignore[no-untyped-def]
    """``settled`` = everything that reduced the balance (payments + credits)."""
    if grand_total > 0 and settled >= grand_total:
        return PaymentStatus.PAID
    if paid > 0 or settled > 0:
        return PaymentStatus.PARTIAL
    return PaymentStatus.UNPAID
