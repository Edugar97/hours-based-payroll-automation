from decimal import Decimal
from fractions import Fraction

import pytest

from payroll_automation.money import allocate, hourly_rate, pay_for_minutes, round_money


def test_hourly_rate_is_2_13():
    assert hourly_rate(Decimal("408.80"), 192) == Decimal("2.13")


def test_half_cent_goes_up_like_excel():
    # 50 min x 2.13 / 60 = 1.775 -> 1.78 (Excel ROUND); Python's round() gives 1.77
    assert pay_for_minutes(50, Decimal("2.13")) == Decimal("1.78")
    assert round(50 * 2.13 / 60, 2) == 1.77


@pytest.mark.parametrize("value, expected", [
    (Fraction(71, 40), "1.78"), (Fraction(-71, 40), "-1.78"), (Fraction(1, 3), "0.33"),
    (Decimal("2.345"), "2.35"), (Decimal("-2.345"), "-2.35"), ("10", "10.00"), (Decimal("0.004999"), "0.00"),
])
def test_round_money(value, expected):
    assert round_money(value) == Decimal(expected)


def test_allocate_sums_exactly_and_difference_to_largest():
    shares = allocate(Decimal("100.00"), {"A": Fraction(1), "B": Fraction(1), "C": Fraction(1)})
    assert sum(shares.values()) == Decimal("100.00")
    assert shares == {"A": Decimal("33.34"), "B": Decimal("33.33"), "C": Decimal("33.33")}


def test_allocate_rejects_empty_weights():
    with pytest.raises(ValueError):
        allocate(Decimal("1.00"), {})
