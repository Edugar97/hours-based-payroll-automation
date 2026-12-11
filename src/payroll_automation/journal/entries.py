"""Payroll journal entries for SAP Business One (section 4.8) and the fixed-vs-hours comparison.

One entry per register, single-area distribution rules (LAB, GRH, NUR, SAL, ADM). MIX01 (the old
fixed 10/30/60 rule) is never used in an entry: it only appears in the comparison.

Accounting design (see docs/business-rules.md): employee ISSS and AFP enter through the
contributions entry, so the payroll entries carry only net pay + income tax. The net of an entry is
the net before advances and without per diem.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font

from ..config import PRODUCTION_AREAS, Month, Params
from ..hours import register_weights
from ..ingest.registers import Register, RegisterRow
from ..money import ZERO, allocate, round_money, to_fraction

ACCOUNTS = {
    "5102-01": "Production labor - wages",
    "5102-02": "Production labor - social security",
    "6101-01": "Administrative salaries",
    "6101-02": "Administrative - social security",
    "6102-01": "Sales salaries",
    "6102-02": "Sales - social security",
    "6102-06": "Sales commissions",
    "2104-03": "Income tax withheld payable",
    "2105-01": "ISSS & INCAF payable",
    "2105-02": "AFP Confia payable",
    "2105-03": "AFP Crecer payable",
    "2107-01": "Net wages payable",
}
WAGE_ACCOUNT = {"LAB": "5102-01", "GRH": "5102-01", "NUR": "5102-01", "ADM": "6101-01", "SAL": "6102-01"}
SS_ACCOUNT = {"LAB": "5102-02", "GRH": "5102-02", "NUR": "5102-02", "ADM": "6101-02", "SAL": "6102-02"}
AREA_ORDER = ("LAB", "GRH", "NUR", "SAL", "ADM")
TXN_PAYROLL, TXN_ADMIN_TAX = "3", "11"


@dataclass
class JournalLine:
    account: str
    debit: Decimal = ZERO
    credit: Decimal = ZERO
    rule: str = ""
    comment: str = ""

    @property
    def account_name(self) -> str:
        return ACCOUNTS[self.account]


@dataclass
class JournalEntry:
    key: str
    date: dt.date
    comment: str
    txn_code: str
    lines: list[JournalLine]
    source_total: Decimal  # what the register says this entry must add up to
    source: str = ""
    warnings: list[str] = field(default_factory=list)

    @property
    def debit(self) -> Decimal:
        return sum((ln.debit for ln in self.lines), ZERO)

    @property
    def credit(self) -> Decimal:
        return sum((ln.credit for ln in self.lines), ZERO)

    @property
    def balanced(self) -> bool:
        return self.debit == self.credit

    @property
    def matches_source(self) -> bool:
        return self.debit == self.source_total

    def by_area(self) -> dict[str, Decimal]:
        out: dict[str, Decimal] = {}
        for ln in self.lines:
            if ln.debit and ln.rule:
                out[ln.rule] = out.get(ln.rule, ZERO) + ln.debit
        return out


def _name(reg: Register) -> str:
    return reg.path.name if reg.path else ""


def entry_net(row: RegisterRow) -> Decimal:
    """Net before advances and without per diem."""
    return row["net_pay"] + row["advances"] - row["per_diem"]


def _debit_lines(amounts: dict[tuple[str, str], Fraction], comment: str) -> list[JournalLine]:
    """Round each (account, rule) amount to cents; the rounding difference goes to the last debit line."""
    keys = sorted(amounts, key=lambda k: (k[0], AREA_ORDER.index(k[1]) if k[1] in AREA_ORDER else 9))
    exact_total = round_money(sum(amounts.values(), Fraction(0)))
    lines = [JournalLine(acc, debit=round_money(amounts[(acc, rule)]), rule=rule, comment=f"{comment} {rule}".strip())
             for acc, rule in keys if amounts[(acc, rule)] != 0]
    diff = exact_total - sum((ln.debit for ln in lines), ZERO)
    if lines and diff:
        lines[-1].debit += diff
    return lines


def _credits(tax: Decimal, net: Decimal, rule: str = "") -> list[JournalLine]:
    out = []
    if tax:
        out.append(JournalLine("2104-03", credit=tax, rule=rule, comment="Income tax withheld"))
    out.append(JournalLine("2107-01", credit=net, rule=rule, comment="Net pay"))
    return out


def _source_total(reg: Register) -> Decimal:
    return sum((entry_net(r) + r["income_tax"] for r in reg.rows), ZERO)


def lab_entry(reg: Register, month: Month) -> JournalEntry:
    debit = _source_total(reg)
    tax = reg.column_sum("income_tax")
    lines = [JournalLine("5102-01", debit=debit, rule="LAB", comment="Wages LAB"), *_credits(tax, debit - tax, "LAB")]
    return JournalEntry("LAB", month.last, f"LAB PAYROLL {month.name} {month.year}", TXN_PAYROLL, lines,
                        debit, _name(reg))


def hours_split_entry(reg: Register, key: str, date: dt.date, comment: str) -> JournalEntry:
    """Each person's cost split with their own LAB/GRH/NUR hours printed on the same register."""
    per_row, _, warnings = register_weights(reg)
    amounts: dict[tuple[str, str], Fraction] = {}
    for i, row in enumerate(reg.rows):
        weights = per_row[row.employee_id or f"{row.name}#{i}"]
        wsum = sum(weights.values(), Fraction(0))
        cost = to_fraction(entry_net(row) + row["income_tax"])
        for area, w in weights.items():
            k = ("5102-01", area)
            amounts[k] = amounts.get(k, Fraction(0)) + cost * w / wsum
    tax = reg.column_sum("income_tax")
    total = _source_total(reg)
    lines = _debit_lines(amounts, "Wages") + _credits(tax, total - tax)
    return JournalEntry(key, date, comment, TXN_PAYROLL, lines, total, _name(reg), warnings)


def security_entry(reg: Register, month: Month, area: str) -> JournalEntry:
    total = _source_total(reg)
    tax = reg.column_sum("income_tax")
    lines = [JournalLine(WAGE_ACCOUNT[area], debit=total, rule=area, comment=f"Wages {area}"), *_credits(tax, total - tax)]
    return JournalEntry("SECURITY", month.last, f"SECURITY PAYROLL {month.name} {month.year}", TXN_PAYROLL, lines,
                        total, _name(reg))


def column_weights(row: RegisterRow) -> dict[str, Fraction]:
    return {a: to_fraction(row[a]) for a in AREA_ORDER if row[a] > 0}


def admin_entries(reg: Register, month: Month) -> list[JournalEntry]:
    wages: dict[tuple[str, str], Fraction] = {}
    taxes: dict[tuple[str, str], Fraction] = {}
    warnings = []
    for row in reg.rows:
        weights = column_weights(row)
        if not weights:
            warnings.append(f"{row.employee_id} {row.name}: no area columns; booked to ADM")
            weights = {"ADM": Fraction(1)}
        wsum = sum(weights.values(), Fraction(0))
        commission = to_fraction(row["commission"])
        if commission:
            k = ("6102-06", "SAL")
            wages[k] = wages.get(k, Fraction(0)) + commission
        rest = to_fraction(entry_net(row)) - commission
        for area, w in weights.items():
            k = (WAGE_ACCOUNT[area], area)
            wages[k] = wages.get(k, Fraction(0)) + rest * w / wsum
            taxes[k] = taxes.get(k, Fraction(0)) + to_fraction(row["income_tax"]) * w / wsum
    net = sum((entry_net(r) for r in reg.rows), ZERO)
    tax = reg.column_sum("income_tax")
    label = f"{month.name} {month.year}"
    salary = JournalEntry("ADMIN", month.last, f"ADMIN PAYROLL {label}", TXN_PAYROLL,
                          _debit_lines(wages, "Wages") + [JournalLine("2107-01", credit=net, comment="Net pay")],
                          net, _name(reg), warnings)
    tax_entry = JournalEntry("ADMIN_TAX", month.last, f"ADMIN INCOME TAX {label}", TXN_ADMIN_TAX,
                             _debit_lines(taxes, "Income tax") +
                             [JournalLine("2104-03", credit=tax, comment="Income tax withheld")],
                             tax, _name(reg))
    return [salary, tax_entry]


def build_entries(disc, month: Month, params: Params) -> list[JournalEntry]:
    entries: list[JournalEntry] = []
    regs = disc.registers
    label = f"{month.name} {month.year}"
    if "LAB" in regs:
        entries.append(lab_entry(regs["LAB"], month))
    if "GNO" in regs:
        entries.append(hours_split_entry(regs["GNO"], "GNO", month.last, f"GREENHOUSE & NURSERY PAYROLL {label}"))
    if "SECURITY" in regs:
        entries.append(security_entry(regs["SECURITY"], month, params["security_area"]))
    if "ADMIN" in regs:
        entries.extend(admin_entries(regs["ADMIN"], month))
    for reg in disc.field_journal:
        entries.append(hours_split_entry(reg, f"FIELD_{reg.cut.isoformat()}", reg.cut,
                                         f"FIELD CREW PAYROLL TO {reg.cut.isoformat()}"))
    return entries


def fixed_vs_hours(entries: list[JournalEntry], params: Params) -> list[dict]:
    rule = params.fixed_split()
    code = params["fixed_split_rule"]["code"]
    out = []
    for e in entries:
        if not (e.key == "GNO" or e.key.startswith("FIELD_")):
            continue
        hours_usd = {a: e.by_area().get(a, ZERO) for a in PRODUCTION_AREAS}
        total = sum(hours_usd.values(), ZERO)
        fixed_usd = allocate(total, {a: rule[a] for a in PRODUCTION_AREAS}, prefer="NUR")
        hours_pct = {a: round_money(hours_usd[a] / total * 100) for a in PRODUCTION_AREAS}
        fixed_pct = {a: round_money(rule[a] * 100) for a in PRODUCTION_AREAS}
        out.append({
            "entry": e.key, "comment": e.comment, "date": e.date.isoformat(), "total": str(total),
            "fixed_rule": code,
            "areas": [{"area": a, "fixed_pct": str(fixed_pct[a]), "hours_pct": str(hours_pct[a]),
                       "difference_points": str(hours_pct[a] - fixed_pct[a]), "fixed_usd": str(fixed_usd[a]),
                       "hours_usd": str(hours_usd[a]), "difference_usd": str(hours_usd[a] - fixed_usd[a])}
                      for a in PRODUCTION_AREAS],
            "max_abs_difference_points": str(max(abs(hours_pct[a] - fixed_pct[a]) for a in PRODUCTION_AREAS)),
        })
    return out


def write_entries(path: Path, entries: list[JournalEntry], comparison: list[dict]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    wb.remove(wb.active)
    bold = Font(bold=True)
    for e in entries:
        ws = wb.create_sheet(e.key[:31])
        ws.append(["Posting date", e.date.isoformat()])
        ws.append(["Comment", e.comment])
        ws.append(["Transaction code", e.txn_code])
        ws.append(["Source", e.source])
        ws.append([])
        ws.append(["account", "account_name", "debit", "credit", "distribution_rule", "line_comment"])
        for cell in ws[6]:
            cell.font = bold
        for ln in e.lines:
            ws.append([ln.account, ln.account_name, float(ln.debit) if ln.debit else None,
                       float(ln.credit) if ln.credit else None, ln.rule, ln.comment])
        ws.append(["TOTAL", "", float(e.debit), float(e.credit), "", "balanced" if e.balanced else "NOT BALANCED"])
        for cell in ws[ws.max_row]:
            cell.font = bold
        for col, width in zip("ABCDEF", (12, 34, 14, 14, 18, 28), strict=True):
            ws.column_dimensions[col].width = width
    ws = wb.create_sheet("FIXED_VS_HOURS")
    ws.append(["entry", "area", "fixed_pct", "hours_pct", "difference_points", "fixed_usd", "hours_usd",
               "difference_usd"])
    for cell in ws[1]:
        cell.font = bold
    for c in comparison:
        for a in c["areas"]:
            ws.append([c["comment"], a["area"], float(a["fixed_pct"]), float(a["hours_pct"]),
                       float(a["difference_points"]), float(a["fixed_usd"]), float(a["hours_usd"]),
                       float(a["difference_usd"])])
    ws.column_dimensions["A"].width = 44
    wb.properties.creator = "payroll-automation"
    wb.properties.lastModifiedBy = "payroll-automation"
    wb.properties.created = wb.properties.modified = dt.datetime(2026, 1, 1)
    wb.save(path)
    return path


def entry_summary(e: JournalEntry) -> dict:
    return {"key": e.key, "date": e.date.isoformat(), "comment": e.comment, "txn_code": e.txn_code,
            "total": str(e.debit), "balanced": e.balanced, "matches_register": e.matches_source,
            "source": e.source, "by_area": {k: str(v) for k, v in e.by_area().items()}, "warnings": e.warnings}
