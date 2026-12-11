"""From a declared amount to salary, additional pay, days and SPU observation codes (section 4.4).

This is the reference implementation. ``filing/verify.py`` recomputes the same lines with an
independent, vectorised pandas implementation and ``filing/workbook.py`` writes the same rules
as Excel formulas so accounting can audit them.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal
from fractions import Fraction

from ..config import Month, Params
from ..money import ZERO, round_money, to_fraction

GROUP_METHOD = {"LAB": "PAYROLL", "GNO": "PAYROLL", "FIELD": "HOURS", "ADMIN": "ADMIN", "SECURITY": "ADMIN"}
GROUP_LABEL = {
    "LAB": "Laboratory operators",
    "GNO": "Greenhouse & nursery operators",
    "FIELD": "Field crew",
    "ADMIN": "Administrative staff",
    "SECURITY": "Security staff",
}
MISSING_ISSS = "000000000"
CODES = {
    "00": "Not used",
    "01": "No changes",
    "02": "Additional pay",
    "05": "Leave (fewer days)",
    "06": "Sick leave",
    "07": "Termination",
    "08": "Hire or re-hire",
    "12": "Employer contribution during ISSS subsidy",
}


@dataclass
class Employee:
    employee_id: str
    dui: str
    isss_number: str
    institution: str
    first_name: str
    second_name: str
    first_surname: str
    second_surname: str
    married_surname: str
    group: str
    method: str
    base_salary: Decimal
    active: bool = True
    hire_date: dt.date | None = None
    termination_date: dt.date | None = None
    subsidy: bool = False

    @property
    def full_name(self) -> str:
        parts = [self.first_name, self.second_name, self.first_surname, self.second_surname]
        name = " ".join(p for p in parts if p)
        return f"{name} de {self.married_surname}" if self.married_surname else name


@dataclass
class MonthInput:
    """What the month brings for one person; every field traces back to a source file."""

    amount: Decimal = ZERO  # declared amount (PAYROLL / HOURS)
    admin_salary: Decimal = ZERO  # ADMIN: sum of the area columns
    admin_additional: Decimal = ZERO  # ADMIN: bonus + commission
    hire_date: dt.date | None = None  # set when the hire falls in the month
    termination_date: dt.date | None = None  # set when the termination falls in the month
    minutes: int = 0  # HOURS: calendar-month minutes (informative)
    premiums: Decimal = ZERO  # HOURS: bonus + night premium + vacation premium (informative)
    sources: list[str] = field(default_factory=list)


@dataclass
class FilingLine:
    employee: Employee
    inputs: MonthInput
    salary: Decimal
    additional: Decimal
    days: int
    code1: str
    code2: str
    status: str
    notes: list[str] = field(default_factory=list)

    @property
    def declared(self) -> Decimal:
        return self.salary + self.additional


def days_for_amount(amount: Decimal, min_wage: Decimal, month_days: int) -> int:
    """Days = INT(amount / (minimum wage / days of month)) - 1, never below 1."""
    daily = to_fraction(min_wage) / month_days
    whole = to_fraction(amount) / daily
    return max(1, int(whole // 1) - 1)


def compute_line(emp: Employee, inp: MonthInput, month: Month, params: Params) -> FilingLine:
    notes: list[str] = []
    if emp.method == "SUBSIDY":
        salary, additional, days, code1 = params.subsidy_amount, ZERO, month.days, "12"
    elif emp.method == "ADMIN":
        salary, additional = round_money(inp.admin_salary), round_money(inp.admin_additional)
        if inp.hire_date:
            days, code1 = (month.last - inp.hire_date).days + 1, "05"
            if additional > 0:
                notes.append("additional pay declared with code 05 on a mid-month hire")
        else:
            days, code1 = month.days, ("02" if additional > 0 else "01")
    else:
        amount = round_money(inp.amount)
        if amount >= emp.base_salary:
            salary, additional, days = emp.base_salary, amount - emp.base_salary, month.days
            code1 = "02" if additional > 0 else "01"
        else:
            salary, additional, code1 = amount, ZERO, "05"
            days = days_for_amount(amount, params.min_wage, month.days)
    if emp.method == "SUBSIDY":
        code2 = "00"
    elif inp.termination_date:
        code2 = "07"
    elif inp.hire_date:
        code2 = "08"
    else:
        code2 = "00"
    status = "OK"
    if emp.isss_number in ("", MISSING_ISSS) or not emp.institution:
        status = "BLOCKED"
        notes.append("missing ISSS number or pension institution: never invented, filled with 000000000")
    return FilingLine(emp, inp, round_money(salary), round_money(additional), days, code1, code2, status, notes)


def hours_amount(minutes: int, rate: Decimal, premiums: Decimal) -> Decimal:
    """HOURS method: calendar-month minutes x hourly rate / 60 (rounded once) + premiums."""
    return round_money(Fraction(minutes) * to_fraction(rate) / 60) + round_money(premiums)
