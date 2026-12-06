from decimal import Decimal

import pytest

from apps.core.money import allocate, line_total, percent_of, quantize_money, sum_money, to_decimal


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1.005", "1.01"),  # half-up, not banker's rounding
        ("1.004", "1.00"),
        ("2.675", "2.68"),  # the classic float trap (2.675 -> 2.67 as float)
        ("-1.005", "-1.01"),
        ("0", "0.00"),
    ],
)
def test_quantize_money_half_up(raw, expected):
    assert quantize_money(raw) == Decimal(expected)


def test_floats_are_rejected():
    with pytest.raises(TypeError):
        to_decimal(0.1)  # type: ignore[arg-type]


def test_line_total_rounds_once():
    # 3 x 33.3333 = 99.9999 -> 100.00
    assert line_total("3", "33.3333") == Decimal("100.00")


def test_document_total_is_sum_of_rounded_lines():
    lines = [line_total("1", "0.005"), line_total("1", "0.005")]
    assert lines == [Decimal("0.01"), Decimal("0.01")]
    assert sum_money(lines) == Decimal("0.02")


def test_percent_of_tax():
    assert percent_of("1000.00", "18") == Decimal("180.00")
    assert percent_of("99.99", "17.5") == Decimal("17.50")


def test_allocate_parts_add_up_exactly():
    parts = allocate("100.00", [Decimal(1), Decimal(1), Decimal(1)])
    assert sum(parts) == Decimal("100.00")
    assert sorted(parts) == [Decimal("33.33"), Decimal("33.33"), Decimal("33.34")]


def test_allocate_rejects_zero_weights():
    with pytest.raises(ValueError):
        allocate("10", [Decimal(0)])
