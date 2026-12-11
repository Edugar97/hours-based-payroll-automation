"""Parameters (config/params.yaml) and the month/path context shared by every command."""

from __future__ import annotations

import calendar
import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

import yaml

from .money import hourly_rate, to_decimal

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PARAMS = REPO_ROOT / "config" / "params.yaml"
DEFAULT_DATA = REPO_ROOT / "data" / "synthetic"
DEFAULT_OUTPUT = REPO_ROOT / "output"

AREAS = ("LAB", "GRH", "NUR", "SAL", "ADM")
PRODUCTION_AREAS = ("LAB", "GRH", "NUR")


@dataclass(frozen=True)
class Params:
    raw: dict

    @classmethod
    def load(cls, path: Path | None = None) -> Params:
        with open(path or DEFAULT_PARAMS, encoding="utf-8") as fh:
            return cls(yaml.safe_load(fh))

    def __getitem__(self, key):
        return self.raw[key]

    def get(self, key, default=None):
        return self.raw.get(key, default)

    @property
    def company_name(self) -> str:
        return self.raw["company_name"]

    @property
    def min_wage(self) -> Decimal:
        return to_decimal(self.raw["min_monthly_wage"]).quantize(Decimal("0.01"))

    @property
    def hourly_rate(self) -> Decimal:
        return hourly_rate(self.min_wage, int(self.raw["hourly_divisor"]))

    def rate(self, scheme: str, key: str) -> Decimal:
        return to_decimal(str(self.raw[scheme][key]))

    @property
    def subsidy_amount(self) -> Decimal:
        return to_decimal(str(self.raw["subsidy_declared_amount"])).quantize(Decimal("0.01"))

    @property
    def anchor_cut(self) -> dt.date:
        value = self.raw["catorcena_anchor_cut"]
        return value if isinstance(value, dt.date) else dt.date.fromisoformat(str(value))

    def fixed_split(self) -> dict[str, Decimal]:
        rule = self.raw["fixed_split_rule"]
        return {a: to_decimal(str(rule[a])) for a in PRODUCTION_AREAS}


@dataclass(frozen=True)
class Month:
    year: int
    month: int

    @classmethod
    def parse(cls, text: str) -> Month:
        """Accept 2026-11, 112026 or 11/2026."""
        t = text.strip()
        if "-" in t:
            y, m = t.split("-")[:2]
        elif "/" in t:
            m, y = t.split("/")
        elif len(t) == 6:
            m, y = t[:2], t[2:]
        else:
            raise ValueError(f"unrecognised month: {text!r}")
        return cls(int(y), int(m))

    @property
    def first(self) -> dt.date:
        return dt.date(self.year, self.month, 1)

    @property
    def last(self) -> dt.date:
        return dt.date(self.year, self.month, self.days)

    @property
    def days(self) -> int:
        return calendar.monthrange(self.year, self.month)[1]

    @property
    def mmyyyy(self) -> str:
        return f"{self.month:02d}{self.year}"

    @property
    def iso(self) -> str:
        return f"{self.year}-{self.month:02d}"

    @property
    def name(self) -> str:
        return calendar.month_name[self.month].upper()

    def prev(self) -> Month:
        return Month(self.year - 1, 12) if self.month == 1 else Month(self.year, self.month - 1)

    def next(self) -> Month:
        return Month(self.year + 1, 1) if self.month == 12 else Month(self.year, self.month + 1)

    def contains(self, day: dt.date) -> bool:
        return day.year == self.year and day.month == self.month

    def __str__(self) -> str:
        return self.iso


def catorcena_cuts(anchor: dt.date, start: dt.date, end: dt.date) -> list[dt.date]:
    """All 14-day cut-off dates between start and end (inclusive)."""
    offset = (start - anchor).days % 14
    first = start + dt.timedelta(days=(14 - offset) % 14)
    cuts, day = [], first
    while day <= end:
        cuts.append(day)
        day += dt.timedelta(days=14)
    return cuts


def catorcena_period(cut: dt.date) -> tuple[dt.date, dt.date]:
    return cut - dt.timedelta(days=13), cut


@dataclass
class Context:
    """Paths and parameters for one monthly run."""

    month: Month
    params: Params
    data_dir: Path = DEFAULT_DATA
    out_root: Path = DEFAULT_OUTPUT
    as_of: dt.date | None = None
    answers: Path | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def inbox(self) -> Path:
        return self.data_dir / self.month.iso / "inbox"

    def inbox_for(self, month: Month) -> Path:
        return self.data_dir / month.iso / "inbox"

    @property
    def shared(self) -> Path:
        return self.data_dir / "shared"

    @property
    def out(self) -> Path:
        path = self.out_root / self.month.iso
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def prev_out(self) -> Path:
        """Where last month's results live: the output folder, or the synthetic base month."""
        prev = self.month.prev()
        candidate = self.out_root / prev.iso
        if (candidate / f"book_{prev.mmyyyy}.xlsx").exists():
            return candidate
        return self.data_dir / prev.iso

    @property
    def effective_as_of(self) -> dt.date:
        return self.as_of or self.month.next().last

    def out_file(self, stem: str, ext: str) -> Path:
        return self.out / f"{stem}_{self.month.mmyyyy}.{ext}"
