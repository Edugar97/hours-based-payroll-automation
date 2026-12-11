"""Allocation of ISSS, AFP and INCAF by area with the portal's per-person detail (section 4.7).

1. Area weight of each person: their ERP minutes per area / their total. Without minutes: the
   legacy percentage table, else the admin register's area columns (with a note). For
   administrative staff ``admin_split_source`` decides (payroll_columns or legacy_percentages).
   No source -> REVIEW (exit code 2).
2. Area base = sum of (salary + additional pay) x weight. ISSS and INCAF use a base capped at
   1,000.00 per person; AFP goes per institution and only with people who contribute to it.
3. Area amount = institution total in the detail x area base / total base, to the cent; the
   rounding difference (below 1.00) goes to the area with the largest base.
4. Journal entry: debits per area (employee + employer contributions and INCAF) with their
   distribution rule; credits per institution. It must balance and match the detail.
5. Reconciliation: portal detail vs the generated CSV, person by person.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font

from ..config import AREAS, Month, Params
from ..erp.activities import MinutesSummary
from ..filing.rules import FilingLine
from ..filing.spu_csv import read_csv
from ..hours import weights_from_minutes
from ..ingest.registers import Register
from ..journal.entries import SS_ACCOUNT, JournalEntry, JournalLine
from ..money import ZERO, allocate, round_money, to_decimal
from ..portal_sim import DetailLine

CONCEPTS = ("ISSS", "INCAF", "AFP_COF", "AFP_MAX")
CREDIT_ACCOUNT = {"ISSS": "2105-01", "INCAF": "2105-01", "AFP_COF": "2105-02", "AFP_MAX": "2105-03"}


@dataclass
class PersonWeight:
    employee_id: str
    name: str
    weights: dict[str, Fraction]
    source: str
    note: str = ""


@dataclass
class Allocation:
    weights: list[PersonWeight]
    bases: dict[str, dict[str, Decimal]]  # concept -> area -> base
    amounts: dict[str, dict[str, Decimal]]  # concept -> area -> amount
    totals: dict[str, Decimal]  # concept -> detail total
    entry: JournalEntry | None
    reconciliation: list[str]
    review: list[str] = field(default_factory=list)
    decisions: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def exit_code(self) -> int:
        return 2 if self.review else 0


def _columns(reg: Register | None, employee_id: str) -> dict[str, Fraction]:
    if not reg:
        return {}
    for row in reg.rows:
        if row.employee_id == employee_id:
            return {a: Fraction(str(row[a])) for a in AREAS if row[a] > 0}
    return {}


def _norm(w: dict[str, Fraction]) -> dict[str, Fraction]:
    s = sum(w.values(), Fraction(0))
    return {a: v / s for a, v in w.items() if v} if s else {}


def resolve_weights(lines: list[FilingLine], minutes: MinutesSummary, legacy: dict, registers: dict[str, Register],
                    split_source: str) -> tuple[list[PersonWeight], list[str], list[str]]:
    out, review, decisions = [], [], []
    for ln in lines:
        e = ln.employee
        mins = minutes.by_area.get(e.employee_id, {})
        reg = registers.get(e.group) if e.group in ("ADMIN", "SECURITY") else None
        cols = _norm(_columns(reg, e.employee_id))
        leg = legacy.get(e.employee_id)
        legw = _norm(leg["weights"]) if leg else {}
        if sum(mins.values()) > 0:
            out.append(PersonWeight(e.employee_id, e.full_name, weights_from_minutes(mins), "ERP minutes"))
            continue
        if e.group in ("ADMIN", "SECURITY") and cols:
            if legw and legw != cols:
                decisions.append(f"{e.employee_id} {e.full_name}: legacy split {_fmt(legw)} differs from the "
                                 f"register columns {_fmt(cols)}; applied admin_split_source={split_source}")
            if split_source == "legacy_percentages" and legw:
                out.append(PersonWeight(e.employee_id, e.full_name, legw, "legacy percentages"))
            else:
                note = "" if legw else "not in the legacy table"
                out.append(PersonWeight(e.employee_id, e.full_name, cols, "register columns", note))
            continue
        if legw:
            out.append(PersonWeight(e.employee_id, e.full_name, legw, "legacy percentages", leg.get("note", "")))
            continue
        if cols:
            out.append(PersonWeight(e.employee_id, e.full_name, cols, "register columns",
                                    "not in the legacy table; used the register columns"))
            continue
        review.append(f"{e.employee_id} {e.full_name}: no ERP minutes, no legacy percentages and no area columns")
        out.append(PersonWeight(e.employee_id, e.full_name, {}, "REVIEW"))
    return out, review, decisions


def _fmt(w: dict[str, Fraction]) -> str:
    return "/".join(f"{a} {float(v) * 100:.0f}%" for a, v in sorted(w.items()))


def allocate_contributions(lines: list[FilingLine], detail: list[DetailLine], weights: list[PersonWeight],
                           month: Month, params: Params) -> Allocation:
    by_dui = {ln.employee.dui: ln for ln in lines}
    wmap = {w.employee_id: w for w in weights}
    cap_isss = to_decimal(str(params["isss"]["base_cap"]))
    cap_incaf = to_decimal(str(params["incaf"]["base_cap"]))
    bases = {c: {a: Fraction(0) for a in AREAS} for c in CONCEPTS}
    totals = {c: ZERO for c in CONCEPTS}
    review = []
    for d in detail:
        ln = by_dui.get(d.employee_document)
        if ln is None:
            review.append(f"portal line {d.employee_document} {d.name}: not in this month's filing")
            continue
        w = wmap[ln.employee.employee_id].weights
        if not w:
            continue
        base = d.base
        parts = {
            "ISSS": (d.isss_employee + d.isss_employer, min(base, cap_isss)),
            "INCAF": (d.incaf, min(base, cap_incaf)),
            f"AFP_{d.pension_institution}": (d.afp_employee + d.afp_employer, base),
        }
        for concept, (amount, b) in parts.items():
            if concept not in bases or amount == 0:
                continue
            totals[concept] += amount
            for a, share in w.items():
                bases[concept][a] += Fraction(b) * share
    amounts: dict[str, dict[str, Decimal]] = {}
    for c in CONCEPTS:
        nonzero = {a: v for a, v in bases[c].items() if v}
        amounts[c] = allocate(totals[c], nonzero) if totals[c] and nonzero else {}
    # journal entry
    debit: dict[str, Decimal] = {}
    for c in CONCEPTS:
        for a, v in amounts[c].items():
            debit[a] = debit.get(a, ZERO) + v
    lines_out = [JournalLine(SS_ACCOUNT[a], debit=debit[a], rule=a, comment=f"ISSS, AFP & INCAF {a}")
                 for a in AREAS if debit.get(a)]
    credits = {"2105-01": totals["ISSS"] + totals["INCAF"], "2105-02": totals["AFP_COF"], "2105-03": totals["AFP_MAX"]}
    names = {"2105-01": "ISSS & INCAF", "2105-02": "AFP Confia (COF)", "2105-03": "AFP Crecer (MAX)"}
    lines_out += [JournalLine(acc, credit=v, comment=names[acc]) for acc, v in credits.items() if v]
    total_detail = sum(totals.values(), ZERO)
    entry = JournalEntry("CONTRIBUTIONS", month.last, f"ISSS AFP INCAF {month.name} {month.year}", "3",
                         lines_out, total_detail, "portal detail")
    base_dec = {c: {a: round_money(v) for a, v in bases[c].items() if v} for c in CONCEPTS}
    return Allocation(weights, base_dec, amounts, totals, entry, [], review)


def reconcile(detail: list[DetailLine], csv_path: Path) -> list[str]:
    """Portal detail vs the generated CSV, person by person. What was uploaded wins: differences
    must be carried into the changes and the book, which is next month's base."""
    csv_rows = {r[4]: r for r in read_csv(csv_path)}
    diffs = []
    seen = set()
    for d in detail:
        r = csv_rows.get(d.employee_document)
        seen.add(d.employee_document)
        if r is None:
            diffs.append(f"{d.employee_document} {d.name}: in the portal detail, not in the generated CSV")
            continue
        pairs = {"ISSS number": (d.employee_isss_number, r[6]), "institution": (d.pension_institution, r[7]),
                 "salary": (f"{d.salary:.2f}", r[13]), "additional pay": (f"{d.additional_pay:.2f}", r[14]),
                 "days": (str(d.days), r[16]), "code 1": (d.code1, r[19]), "code 2": (d.code2, r[20])}
        for name, (portal, ours) in pairs.items():
            if portal != ours:
                diffs.append(f"{d.employee_document} {d.name}: {name} portal={portal} CSV={ours}; "
                             f"update the changes and the book")
    for dui in csv_rows:
        if dui not in seen:
            diffs.append(f"{dui}: in the generated CSV, not in the portal detail")
    return diffs


def write_allocation(path: Path, alloc: Allocation) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    bold = Font(bold=True)
    ws = wb.active
    ws.title = "WEIGHTS"
    ws.append(["employee_id", "name", "source", *AREAS, "note"])
    for w in alloc.weights:
        ws.append([w.employee_id, w.name, w.source, *[float(round_money(w.weights.get(a, 0) * 100)) for a in AREAS], w.note])
    ws2 = wb.create_sheet("BASES_AND_AMOUNTS")
    ws2.append(["concept", "area", "base", "amount"])
    for c in CONCEPTS:
        for a in AREAS:
            if a in alloc.bases[c] or a in alloc.amounts[c]:
                ws2.append([c, a, float(alloc.bases[c].get(a, 0)), float(alloc.amounts[c].get(a, 0))])
        ws2.append([c, "TOTAL (portal detail)", float(sum(alloc.bases[c].values(), ZERO)), float(alloc.totals[c])])
    ws3 = wb.create_sheet("ENTRY")
    e = alloc.entry
    ws3.append(["Posting date", e.date.isoformat()])
    ws3.append(["Comment", e.comment])
    ws3.append(["Transaction code", e.txn_code])
    ws3.append([])
    ws3.append(["account", "account_name", "debit", "credit", "distribution_rule", "line_comment"])
    for ln in e.lines:
        ws3.append([ln.account, ln.account_name, float(ln.debit) or None, float(ln.credit) or None, ln.rule, ln.comment])
    ws3.append(["TOTAL", "", float(e.debit), float(e.credit), "", "balanced" if e.balanced else "NOT BALANCED"])
    ws4 = wb.create_sheet("RECONCILIATION")
    ws4.append(["difference"])
    for r in alloc.reconciliation or ["No differences between the portal detail and the generated CSV"]:
        ws4.append([r])
    for sheet in wb.worksheets:
        for cell in sheet[1]:
            cell.font = bold
        sheet.column_dimensions["A"].width = 16
        sheet.column_dimensions["B"].width = 34
    wb.properties.creator = "payroll-automation"
    wb.properties.lastModifiedBy = "payroll-automation"
    wb.properties.created = wb.properties.modified = dt.datetime(2026, 1, 1)
    wb.save(path)
    return path
