"""The hours engine.

* Minute-exact hours: minutes come straight from the ERP activity log; they are never rounded to
  hours before money is computed (minutes x rate / 60, rounded once, Excel-style).
* Field crew are paid per 14-day period (*catorcena*) but declared per calendar month: their
  declared amount uses the minutes of the calendar month, plus the premiums of the periods whose
  cut-off date falls in the month.
* Allocation by real hours: every person's cost is split with their own minutes per area instead
  of a fixed percentage.
* Detection by hours: probable terminations (low minutes and no activity at month end).
"""

from __future__ import annotations

import datetime as dt
import statistics
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction

from .config import PRODUCTION_AREAS, Month
from .erp.activities import MinutesSummary
from .ingest.registers import Register, RegisterRow
from .money import ZERO, round_money
from .filing.rules import hours_amount

PREMIUM_COLUMNS = ("bonus", "night_premium", "vacation_premium")


def field_premiums(registers: list[Register], employee_id: str) -> Decimal:
    """Bonus + night premium + vacation premium of the given (already filtered) registers."""
    total = ZERO
    for reg in registers:
        for row in reg.rows:
            if row.employee_id == employee_id:
                total += sum((row[c] for c in PREMIUM_COLUMNS), ZERO)
    return total


def field_amount(minutes: int, rate: Decimal, premiums: Decimal) -> Decimal:
    return hours_amount(minutes, rate, premiums)


def calendar_vs_catorcena(cuts: list[dt.date], month: Month) -> dict[str, list[dt.date]]:
    """Which 14-day periods feed the month: premiums follow the cut-off date."""
    return {"premiums_from": [c for c in cuts if month.contains(c)]}


def weights_from_minutes(by_area: dict[str, int]) -> dict[str, Fraction]:
    total = sum(by_area.values())
    if total == 0:
        return {}
    return {a: Fraction(m, total) for a, m in by_area.items() if m}


@dataclass
class AttritionFlag:
    employee_id: str
    name: str
    minutes: int
    median_minutes: float
    last_activity: dt.date | None
    reason: str


def probable_terminations(summary: MinutesSummary, field_ids: list[str], month: Month,
                          threshold: float) -> list[AttritionFlag]:
    """Field crew whose month minutes are below threshold x crew median AND whose last activity
    is before the end of the month. The proposed termination date is the last activity."""
    totals = {e: summary.total(e) for e in field_ids}
    if not totals:
        return []
    median = statistics.median(totals.values())
    flags = []
    for emp, minutes in sorted(totals.items()):
        last = summary.last_activity.get(emp)
        if minutes < threshold * median and (last is None or last < month.last):
            flags.append(AttritionFlag(emp, summary.names.get(emp, ""), minutes, float(median), last,
                                       f"{minutes} min < {threshold:g} x crew median ({median:g} min); "
                                       f"last activity {last.isoformat() if last else 'none'}"))
    return flags


def row_hours(row: RegisterRow) -> dict[str, Fraction]:
    return {a: Fraction(str(row.hours.get(a) or 0)) for a in PRODUCTION_AREAS}


def register_weights(reg: Register) -> tuple[dict[str, dict[str, Fraction]], dict[str, Fraction], list[str]]:
    """Per-row LAB/GRH/NUR weights from the hours printed on the same register.

    Rows without hours fall back to the hours of the whole register (with a warning, except
    for the transport line, which never has hours)."""
    total = {a: Fraction(0) for a in PRODUCTION_AREAS}
    for row in reg.rows:
        for a, h in row_hours(row).items():
            total[a] += h
    warnings, per_row = [], {}
    for i, row in enumerate(reg.rows):
        key = row.employee_id or f"{row.name}#{i}"
        h = row_hours(row)
        if sum(h.values()) > 0:
            per_row[key] = {a: v for a, v in h.items() if v}
        else:
            per_row[key] = {a: v for a, v in total.items() if v}
            if not row.is_transport:
                warnings.append(f"{reg.label}: {row.employee_id} {row.name} has no printed hours; "
                                f"split with the hours of the whole register")
    return per_row, {a: v for a, v in total.items() if v}, warnings


def shares_pct(weights: dict[str, Fraction]) -> dict[str, Decimal]:
    total = sum(weights.values(), Fraction(0))
    if total == 0:
        return {}
    return {a: round_money(w / total * 100) for a, w in weights.items()}
