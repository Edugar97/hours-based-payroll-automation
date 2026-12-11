"""Common model for payroll registers read from PDF or Excel."""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from ..money import ZERO

KINDS = {
    "LAB OPERATORS": "LAB",
    "GREENHOUSE & NURSERY OPERATORS": "GNO",
    "FIELD CREW": "FIELD",
    "ADMINISTRATIVE STAFF": "ADMIN",
    "SECURITY STAFF": "SECURITY",
}
KIND_LABEL = {v: k.title().replace("Lab ", "LAB ") for k, v in KINDS.items()}
HOURS_COLUMNS = {"LAB": "hours_lab", "GRH": "hours_grh", "NUR": "hours_nur"}
MONEY_COLUMNS = ["regular_pay", "overtime_pay", "night_premium", "bonus", "vacation_premium", "per_diem", "total",
                 "isss_withheld", "afp_withheld", "income_tax", "advances", "net_pay"]
EXCEL_MONEY = ["LAB", "GRH", "NUR", "SAL", "ADM", "bonus", "commission", "total", "isss_withheld", "afp_withheld",
               "income_tax", "advances", "net_pay"]

RE_KIND = re.compile(r"Payroll register:\s*(.+)")
RE_PERIOD = re.compile(r"Period:\s*(\d{4}-\d{2}-\d{2})\s*to\s*(\d{4}-\d{2}-\d{2})")
RE_GENERATED = re.compile(r"Generated:\s*(\d{4}-\d{2}-\d{2} \d{2}:\d{2})")


class RegisterError(ValueError):
    """A register that cannot be read the way the process expects."""


@dataclass
class RegisterRow:
    employee_id: str
    name: str
    values: dict[str, Decimal]
    hours: dict[str, Decimal | None] = field(default_factory=dict)
    cost_center_legacy: str = ""

    def __getitem__(self, key: str) -> Decimal:
        return self.values.get(key, ZERO)

    @property
    def is_transport(self) -> bool:
        return not self.employee_id and self.name.upper().startswith("TRANSPORT")

    @property
    def has_hours(self) -> bool:
        return any(v not in (None, ZERO) for v in self.hours.values())


@dataclass
class Register:
    path: Path
    kind: str
    period_start: dt.date
    period_end: dt.date
    generated: dt.datetime
    rows: list[RegisterRow]
    printed_total: dict[str, Decimal] = field(default_factory=dict)
    fmt: str = "pdf"
    total_formulas: dict[str, str] = field(default_factory=dict)
    first_data_row: int = 0
    last_data_row: int = 0

    @property
    def cut(self) -> dt.date:
        return self.period_end

    @property
    def label(self) -> str:
        if self.kind == "FIELD":
            return f"Field crew register to {self.period_end.isoformat()}"
        return f"{KIND_LABEL[self.kind]} register {self.period_start:%Y-%m}"

    def column_sum(self, column: str) -> Decimal:
        return sum((r[column] for r in self.rows), ZERO)

    def total_mismatches(self) -> list[str]:
        """Columns whose rows do not add up to the printed TOTAL (to the cent)."""
        out = []
        for col, printed in self.printed_total.items():
            got = self.column_sum(col) if col not in HOURS_COLUMNS.values() else sum(
                (r.hours.get(_area(col)) or ZERO for r in self.rows), ZERO)
            if got != printed:
                out.append(f"{col}: rows add up to {got:.2f}, printed TOTAL {printed:.2f}")
        return out


def _area(hours_col: str) -> str:
    return next(a for a, c in HOURS_COLUMNS.items() if c == hours_col)


def parse_header(text: str, source: Path) -> tuple[str, dt.date, dt.date, dt.datetime]:
    kind = RE_KIND.search(text)
    period = RE_PERIOD.search(text)
    generated = RE_GENERATED.search(text)
    if not (kind and period and generated):
        raise RegisterError(f"{source.name}: register header (type, period, generated) not found")
    label = kind.group(1).strip().upper()
    if label not in KINDS:
        raise RegisterError(f"{source.name}: unknown register type {label!r}")
    return (KINDS[label], dt.date.fromisoformat(period.group(1)), dt.date.fromisoformat(period.group(2)),
            dt.datetime.strptime(generated.group(1), "%Y-%m-%d %H:%M"))
