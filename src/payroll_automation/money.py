"""Money helpers: Decimal everywhere, exact fractions for minutes x rate, Excel-compatible rounding.

Excel's ROUND sends the half cent away from zero (1.775 -> 1.78). Python's built-in
``round`` works on binary floats, where 1.775 is stored as 1.77499999..., and also uses
banker's rounding, so ``round(1.775, 2)`` returns 1.77. Payroll files must match the
spreadsheet that accounting audits, so every amount goes through :func:`round_money`.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction

CENT = Decimal("0.01")
ZERO = Decimal("0.00")

Number = int | str | Decimal | Fraction


def to_decimal(value: Number | float | None) -> Decimal:
    """Convert a value to Decimal without going through binary floats when possible."""
    if value is None or value == "":
        return ZERO
    if isinstance(value, Decimal):
        return value
    if isinstance(value, Fraction):
        return Decimal(value.numerator) / Decimal(value.denominator)
    if isinstance(value, float):
        # Spreadsheet readers may hand back floats; their repr is the shortest exact string.
        return Decimal(repr(value))
    return Decimal(str(value).strip())


def to_fraction(value: Number | float) -> Fraction:
    if isinstance(value, Fraction):
        return value
    return Fraction(to_decimal(value))


def round_money(value: Number | float) -> Decimal:
    """Round to cents with the half cent going away from zero, like Excel's ROUND(x, 2).

    Fractions are rounded exactly (no intermediate decimal expansion).
    """
    if isinstance(value, Fraction):
        cents = value * 100
        sign = -1 if cents < 0 else 1
        n = abs(cents)
        whole = n.numerator // n.denominator
        if n - whole >= Fraction(1, 2):
            whole += 1
        return (Decimal(sign * whole) / 100).quantize(CENT)
    return to_decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def hourly_rate(min_monthly_wage: Number, hourly_divisor: int) -> Decimal:
    """hourly_rate = ROUND(min_monthly_wage / divisor, 2); 408.80 / 192 -> 2.13."""
    return round_money(to_fraction(min_monthly_wage) / hourly_divisor)


def pay_for_minutes(minutes: int, rate: Number) -> Decimal:
    """Minutes x hourly rate / 60, rounded once at the end: 50 min x 2.13 -> 1.78."""
    return round_money(Fraction(minutes) * to_fraction(rate) / 60)


def fmt(value: Decimal) -> str:
    """Two-decimal string with a dot, as the SPU file expects."""
    return f"{round_money(value):.2f}"


def allocate(total: Decimal, weights: dict[str, Fraction | Decimal], prefer: str | None = None) -> dict[str, Decimal]:
    """Split ``total`` in cents proportionally to ``weights``.

    Each share is rounded to cents; the rounding difference goes to ``prefer`` (default: the key
    with the largest weight, first in insertion order on ties). The result always sums to ``total``.
    """
    total = round_money(total)
    keys = [k for k, w in weights.items() if w != 0]
    if not keys:
        raise ValueError("cannot allocate over empty weights")
    wsum = sum((to_fraction(weights[k]) for k in keys), Fraction(0))
    if wsum == 0:
        raise ValueError("weights sum to zero")
    shares = {k: round_money(to_fraction(total) * to_fraction(weights[k]) / wsum) for k in keys}
    diff = total - sum(shares.values(), ZERO)
    if diff:
        target = prefer if prefer in shares else max(keys, key=lambda k: to_fraction(weights[k]))
        shares[target] += diff
    return shares
