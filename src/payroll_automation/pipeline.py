"""One monthly run, step by step. Each CLI command calls one of these steps; ``run_month`` chains
them. Every step writes its outputs and a JSON summary to ``output/YYYY-MM/``; the monthly guide is
built only from those summaries."""

from __future__ import annotations

import copy
import datetime as dt
import json
import shutil
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from .allocation.contributions import allocate_contributions, reconcile, resolve_weights, write_allocation
from .config import Context, Month
from .erp.activities import MinutesSummary, compare_minutes, load_extract, load_legacy_export, summarize
from .filing import spu_csv, verify
from .filing.changes import (
    Confirmed,
    Proposal,
    apply_answers,
    lookup_uploaded_csv,
    proposals_json,
    termination_proposal,
    write_proposals,
)
from .filing.rules import GROUP_METHOD, MISSING_ISSS, Employee, FilingLine, MonthInput, compute_line
from .filing.workbook import read_book, write_book
from .hours import field_amount, field_premiums, probable_terminations
from .ingest.discovery import (
    Discovery,
    discover,
    load_contracts,
    load_legacy_percentages,
    rel,
    review_payload,
    write_json,
)
from .journal.entries import build_entries, entry_summary, fixed_vs_hours, write_entries
from .money import ZERO
from .portal_sim import read_detail, simulate, write_detail


def load_json(path: Path) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


# ----------------------------------------------------------------- activities

@dataclass
class ActivityResult:
    summary: MinutesSummary
    differences: list[dict]
    export_used: bool
    rows: int

    @property
    def exit_code(self) -> int:
        return 2 if self.differences else 0


def step_activities(ctx: Context, disc: Discovery) -> ActivityResult:
    _, erp = load_extract(disc.erp_path)
    diffs: list[dict] = []
    if disc.export_path:
        diffs = compare_minutes(erp, load_legacy_export(disc.export_path))
        if diffs:
            disc.discarded.append({"file": rel(disc.export_path, ctx.data_dir),
                                   "reason": f"legacy activity export is stale: {len(diffs)} operators differ "
                                             f"from the ERP; the ERP is used (validation 4)"})
            disc.selected = [s for s in disc.selected if s["role"] != "legacy activity export"]
            disc.warnings.append(f"legacy activity export differs from the ERP for {len(diffs)} operators; "
                                 f"discarded, ERP minutes used")
    summary = summarize(erp, ctx.month.first, ctx.month.last, ctx.params["absent_activity"])
    out = ctx.out_file("minutes_by_area", "csv")
    with open(out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("employee_id,operator,LAB,GRH,NUR,total,absent_minutes,last_activity\n")
        for emp in sorted(summary.by_area):
            a = summary.by_area[emp]
            fh.write(f"{emp},{summary.names.get(emp, '')},{a.get('LAB', 0)},{a.get('GRH', 0)},{a.get('NUR', 0)},"
                     f"{summary.total(emp)},{summary.absent_minutes.get(emp, 0)},{summary.last_activity[emp]}\n")
    return ActivityResult(summary, diffs, bool(disc.export_path) and not diffs, len(erp))


# -------------------------------------------------------------------- changes

@dataclass
class ChangesResult:
    proposals: list[Proposal]
    confirmed: Confirmed
    prev_employees: list[Employee]
    contracts: dict
    uninsured: list[dict]
    notes: list[str] = field(default_factory=list)


def register_people(disc: Discovery) -> tuple[dict[str, str], list[dict]]:
    """employee_id -> group for everybody paid in the month's registers; uninsured field crew apart."""
    people: dict[str, str] = {}
    uninsured: dict[str, dict] = {}
    for kind in ("LAB", "GNO", "ADMIN", "SECURITY"):
        reg = disc.registers.get(kind)
        for row in reg.rows if reg else []:
            people[row.employee_id] = kind
    for reg in disc.field_spu:
        for row in reg.rows:
            if row.is_transport:
                uninsured.setdefault("TRANSPORT", {"employee_id": "", "name": "TRANSPORT line",
                                                   "reason": "transport line: not a person"})
            elif row["isss_withheld"] > 0:
                people[row.employee_id] = "FIELD"
            elif row.employee_id not in people:
                uninsured.setdefault(row.employee_id, {"employee_id": row.employee_id, "name": row.name,
                                                       "reason": "field crew without ISSS withholding: not declared"})
    for emp in list(uninsured):
        if emp in people:
            uninsured.pop(emp)
    return people, sorted(uninsured.values(), key=lambda d: d["employee_id"])


def step_changes(ctx: Context, disc: Discovery, act: ActivityResult) -> ChangesResult:
    month, params = ctx.month, ctx.params
    prev_book = ctx.prev_out / f"book_{month.prev().mmyyyy}.xlsx"
    _, prev_emps = read_book(prev_book)
    prev = {e.employee_id: e for e in prev_emps}
    contracts = load_contracts(ctx.shared / "contracts.xlsx")
    people, uninsured = register_people(disc)
    proposals: list[Proposal] = []
    notes: list[str] = []

    hire_ids = {e for e in people if e not in prev}
    hire_ids |= {e for e, c in contracts.items()
                 if e not in prev and c.get("hire_date") and c["hire_date"] <= month.last}
    for emp in sorted(hire_ids):
        c = contracts.get(emp)
        if not c:
            proposals.append(Proposal("HIRE", emp, "", "paid in a register but not in the contracts file",
                                      {}, "contract data (DUI, names, base salary, hire date), ISSS number, institution"))
            continue
        name = " ".join(str(c.get(k) or "") for k in ("first_name", "first_surname")).strip()
        proposals.append(Proposal("HIRE", emp, name, f"hire on {c['hire_date']} ({c['group']}); not in last month's book",
                                  {"hire_date": c["hire_date"].isoformat(), "group": c["group"],
                                   "base_salary": str(c["base_salary"]), "code2": "08"},
                                  "ISSS number (9 digits) and pension institution (COF or MAX)"))
        if c["group"] in ("ADMIN", "SECURITY") and month.contains(c["hire_date"]) and c["hire_date"] > month.first:
            days = (month.last - c["hire_date"]).days + 1
            proposals.append(Proposal("ADJUSTMENT", emp, name, f"mid-month hire: {days} days from {c['hire_date']}",
                                      {"days": days, "code1": "05"}, "confirm days and code 05"))

    uploaded = ctx.prev_out / f"{month.prev().mmyyyy}.csv"
    for e in prev.values():
        if e.active and (not e.isss_number or e.isss_number == MISSING_ISSS or not e.institution):
            found = lookup_uploaded_csv(uploaded, e.dui)
            if found:
                e.isss_number, e.institution = found["isss_number"], found["institution"]
                notes.append(f"{e.employee_id}: affiliation missing in the book, taken from the uploaded "
                             f"{uploaded.name}")
            else:
                proposals.append(Proposal("AFFILIATION", e.employee_id, e.full_name,
                                          "affiliation missing in the book and in last month's uploaded CSV",
                                          {}, "ISSS number (9 digits) and pension institution (COF or MAX)"))

    field_ids = [e.employee_id for e in prev.values() if e.active and e.group == "FIELD" and not e.subsidy]
    flags = probable_terminations(act.summary, field_ids, month, float(params["attrition_threshold"]))
    flagged = {f.employee_id for f in flags}
    proposals += [termination_proposal(f) for f in flags]
    for e in sorted(prev.values(), key=lambda x: x.employee_id):
        if e.active and not e.subsidy and e.employee_id not in people and e.employee_id not in flagged:
            last = act.summary.last_activity.get(e.employee_id)
            proposals.append(Proposal("TERMINATION", e.employee_id, e.full_name,
                                      "active last month and in no register this month",
                                      {"date": last.isoformat() if last else None, "code2": "07"},
                                      "confirm termination and date"))
        if e.active and e.subsidy:
            proposals.append(Proposal("SUBSIDY", e.employee_id, e.full_name, "ISSS subsidy active last month",
                                      {"status": "continues", "code1": "12", "amount": str(params.subsidy_amount)},
                                      "starts, continues or ends"))

    answers = load_json(ctx.answers) if ctx.answers and ctx.answers.exists() else None
    confirmed = apply_answers(proposals, answers)
    write_proposals(ctx.out / "changes_proposed.xlsx", proposals)
    write_json(ctx.out / "changes_confirmed.json", confirmed.to_json(month.mmyyyy))
    return ChangesResult(proposals, confirmed, list(prev.values()), contracts, uninsured, notes)


# --------------------------------------------------------------------- filing

@dataclass
class FilingResult:
    lines: list[FilingLine]
    employees: list[Employee]
    status: str
    csv_path: Path
    book_path: Path
    summary: dict

    @property
    def exit_code(self) -> int:
        return 0 if self.status == "OK" else 2


def build_roster(ch: ChangesResult, month: Month) -> dict[str, Employee]:
    employees = {e.employee_id: copy.copy(e) for e in ch.prev_employees}
    c = ch.confirmed
    for emp, h in c.hires.items():
        if emp in employees:  # affiliation completed for somebody already in the book
            employees[emp].isss_number, employees[emp].institution = h["isss_number"], h["institution"]
            continue
        k = ch.contracts.get(emp)
        if not k:
            continue
        employees[emp] = Employee(
            employee_id=emp, dui=str(k["dui"]), isss_number=h["isss_number"], institution=h["institution"],
            first_name=str(k["first_name"]), second_name=str(k["second_name"]),
            first_surname=str(k["first_surname"]), second_surname=str(k["second_surname"]),
            married_surname=str(k["married_surname"]), group=str(k["group"]), method=GROUP_METHOD[str(k["group"])],
            base_salary=Decimal(str(k["base_salary"])).quantize(Decimal("0.01")), active=True,
            hire_date=h.get("hire_date") or k.get("hire_date"), termination_date=None, subsidy=False)
    for emp, day in c.terminations.items():
        if emp in employees:
            employees[emp].termination_date = day
    for emp, status in c.subsidies.items():
        if emp in employees:
            e = employees[emp]
            if status == "ends":
                e.subsidy, e.method = False, GROUP_METHOD[e.group]
            else:
                e.subsidy, e.method = True, "SUBSIDY"
    return employees


def month_input(e: Employee, ctx: Context, disc: Discovery, act: ActivityResult) -> tuple[MonthInput | None, str]:
    month, params = ctx.month, ctx.params
    inp = MonthInput()
    if e.hire_date and month.contains(e.hire_date):
        inp.hire_date = e.hire_date
    if e.termination_date and month.contains(e.termination_date):
        inp.termination_date = e.termination_date
    if e.method == "SUBSIDY":
        inp.sources.append("ISSS subsidy (confirmed)")
        return inp, ""
    if e.method == "PAYROLL":
        reg = disc.registers.get(e.group)
        rows = [r for r in (reg.rows if reg else []) if r.employee_id == e.employee_id]
        if not rows:
            return None, f"{e.employee_id} {e.full_name}: active but not in the {e.group} register; not declared"
        total = sum((r["total"] for r in rows), ZERO)
        if params.get("subtract_per_diem"):
            total -= sum((r["per_diem"] for r in rows), ZERO)
        inp.amount = total
        inp.sources.append(reg.path.name)
        return inp, ""
    if e.method == "HOURS":
        minutes = act.summary.total(e.employee_id)
        premiums = field_premiums(disc.field_spu, e.employee_id)
        if minutes == 0 and premiums == 0:
            return None, f"{e.employee_id} {e.full_name}: no minutes and no premiums in {month}; not declared"
        inp.minutes, inp.premiums = minutes, premiums
        inp.amount = field_amount(minutes, params.hourly_rate, premiums)
        inp.sources += ["ERP minutes"] + [r.path.name for r in disc.field_spu]
        return inp, ""
    reg = disc.registers.get(e.group)
    row = next((r for r in (reg.rows if reg else []) if r.employee_id == e.employee_id), None)
    if row is None:
        return None, f"{e.employee_id} {e.full_name}: active but not in the {e.group} register; not declared"
    inp.admin_salary = sum((row[a] for a in ("LAB", "GRH", "NUR", "SAL", "ADM")), ZERO)
    inp.admin_additional = row["bonus"] + row["commission"]
    inp.amount = inp.admin_salary + inp.admin_additional
    inp.sources.append(reg.path.name)
    return inp, ""


def step_filing(ctx: Context, disc: Discovery, act: ActivityResult, ch: ChangesResult) -> FilingResult:
    month, params = ctx.month, ctx.params
    roster = build_roster(ch, month)
    lines, warnings = [], []
    for e in sorted(roster.values(), key=lambda x: x.employee_id):
        if not e.active:
            continue
        inp, warn = month_input(e, ctx, disc, act)
        if inp is None:
            warnings.append(warn)
            continue
        if e.isss_number in ("", MISSING_ISSS):
            e.isss_number = MISSING_ISSS
        lines.append(compute_line(e, inp, month, params))
    csv_path = spu_csv.write_csv(ctx.out / spu_csv.file_name(month), lines, month, params)
    validator = spu_csv.validate(csv_path, month, params)
    blocked = [ln for ln in lines if ln.status == "BLOCKED"]
    employees = sorted(roster.values(), key=lambda x: (spu_csv.GROUP_ORDER.get(x.group, 9), x.employee_id))
    sources = [{"role": s["role"], "file": s["file"], "detail": s.get("detail", "")} for s in disc.selected]
    book_path = ctx.out_file("book", "xlsx")
    control = {"status": "pending"}
    write_book(book_path, month, params, employees, lines, control, sources)
    diffs = verify.compare(book_path, csv_path)
    lo_status, lo_notes = verify.libreoffice_check(book_path, csv_path)
    status = "BLOCKED" if blocked else ("REVIEW" if (validator or diffs or lo_status == "differences") else "OK")
    codes: dict[str, int] = {}
    for ln in lines:
        for code in (ln.code1, ln.code2):
            if code != "00":
                codes[code] = codes.get(code, 0) + 1
    groups: dict[str, int] = {}
    for ln in lines:
        groups[ln.employee.group] = groups.get(ln.employee.group, 0) + 1
    summary = {
        "period": month.mmyyyy, "status": status, "csv": csv_path.name, "book": book_path.name,
        "lines": len(lines), "salary": str(sum((ln.salary for ln in lines), ZERO)),
        "additional_pay": str(sum((ln.additional for ln in lines), ZERO)),
        "declared": str(sum((ln.declared for ln in lines), ZERO)),
        "by_group": groups, "codes": dict(sorted(codes.items())),
        "blocked": [f"{ln.employee.employee_id} {ln.employee.full_name}" for ln in blocked],
        "excluded": ch.uninsured, "validator_errors": validator, "verification_differences": diffs,
        "libreoffice": {"status": lo_status, "notes": lo_notes}, "warnings": warnings,
        "pending": ch.confirmed.pending, "notes": ch.notes,
        "hourly_rate": str(params.hourly_rate),
        "lines_detail": [{"employee_id": ln.employee.employee_id, "name": ln.employee.full_name,
                          "group": ln.employee.group, "method": ln.employee.method, "amount": str(ln.inputs.amount),
                          "minutes": ln.inputs.minutes, "salary": str(ln.salary), "additional": str(ln.additional),
                          "days": ln.days, "code1": ln.code1, "code2": ln.code2, "status": ln.status}
                         for ln in spu_csv.sort_lines(lines)],
    }
    control = {"status": status, "lines": len(lines), "declared (salary + additional)": summary["declared"],
               "blocked": len(blocked), "validator errors": len(validator), "independent check differences": len(diffs),
               "LibreOffice recalculation": lo_status}
    write_book(book_path, month, params, employees, lines, control, sources)
    write_json(ctx.out_file("filing_summary", "json"), summary)
    return FilingResult(lines, employees, status, csv_path, book_path, summary)


# ------------------------------------------------------------ portal & allocation

def step_portal(ctx: Context) -> Path:
    csv_path = ctx.out / spu_csv.file_name(ctx.month)
    detail = simulate(csv_path, ctx.params)
    return write_detail(ctx.out_file("portal_detail", "xlsx"), detail, ctx.month)


def step_allocate(ctx: Context, disc: Discovery, act: ActivityResult, filing: FilingResult,
                  detail_path: Path | None = None) -> dict:
    detail_path = detail_path or ctx.out_file("portal_detail", "xlsx")
    detail = read_detail(detail_path)
    legacy = load_legacy_percentages(ctx.shared / "legacy_percentages.xlsx")
    weights, review, decisions = resolve_weights(filing.lines, act.summary, legacy, disc.registers,
                                                 ctx.params["admin_split_source"])
    alloc = allocate_contributions(filing.lines, detail, weights, ctx.month, ctx.params)
    alloc.review += review
    alloc.decisions += decisions
    alloc.reconciliation = reconcile(detail, filing.csv_path)
    write_allocation(ctx.out_file("allocation", "xlsx"), alloc)
    e = alloc.entry
    summary = {
        "period": ctx.month.mmyyyy, "status": "REVIEW" if alloc.review else "OK",
        "admin_split_source": ctx.params["admin_split_source"],
        "bases": {c: {a: str(v) for a, v in d.items()} for c, d in alloc.bases.items()},
        "amounts": {c: {a: str(v) for a, v in d.items()} for c, d in alloc.amounts.items()},
        "totals": {c: str(v) for c, v in alloc.totals.items()},
        "entry": entry_summary(e) | {"debit": str(e.debit), "credit": str(e.credit),
                                    "lines": [{"account": ln.account, "name": ln.account_name, "debit": str(ln.debit),
                                               "credit": str(ln.credit), "rule": ln.rule} for ln in e.lines]},
        "entry_matches_detail": e.debit == sum(alloc.totals.values(), ZERO),
        "reconciliation": alloc.reconciliation, "review": alloc.review, "decisions": alloc.decisions,
        "weight_sources": {s: sum(1 for w in weights if w.source == s) for s in sorted({w.source for w in weights})},
        "weight_notes": [f"{w.employee_id} {w.name}: {w.note}" for w in weights if w.note],
    }
    write_json(ctx.out_file("allocation_summary", "json"), summary)
    return summary


# -------------------------------------------------------------------- journal

def step_journal(ctx: Context, disc: Discovery) -> dict:
    entries = build_entries(disc, ctx.month, ctx.params)
    comparison = fixed_vs_hours(entries, ctx.params)
    write_entries(ctx.out_file("journal_entries", "xlsx"), entries, comparison)
    write_json(ctx.out_file("fixed_vs_hours", "json"), {"period": ctx.month.mmyyyy, "comparison": comparison})
    cuts = [r.cut for r in disc.field_journal]
    last = max(cuts) if cuts else disc.last_field_cut
    problems = [f"{e.key}: not balanced" for e in entries if not e.balanced]
    problems += [f"{e.key}: total {e.debit} differs from its register {e.source_total}" for e in entries
                 if not e.matches_source]
    summary = {
        "period": ctx.month.mmyyyy, "last_field_cut": last.isoformat() if last else None,
        "entries": [entry_summary(e) for e in entries], "count": len(entries),
        "status": "REVIEW" if problems else "OK", "problems": problems,
        "warnings": [w for e in entries for w in e.warnings],
    }
    write_json(ctx.out_file("journal_summary", "json"), summary)
    return summary


# ---------------------------------------------------------------- whole month

@dataclass
class MonthResult:
    exit_code: int
    status: str
    out: Path
    messages: list[str]


def run_month(ctx: Context, guide: bool = True) -> MonthResult:
    msgs: list[str] = []
    disc = discover(ctx)
    if disc.errors:
        write_json(ctx.out_file("review", "json"), review_payload(disc, ctx))
        return MonthResult(2, "REVIEW", ctx.out, disc.errors)
    act = step_activities(ctx, disc)
    ch = step_changes(ctx, disc, act)
    filing = step_filing(ctx, disc, act, ch)
    step_portal(ctx)
    alloc = step_allocate(ctx, disc, act, filing)
    journal = step_journal(ctx, disc)
    disc.decisions += alloc["decisions"]
    review = review_payload(disc, ctx, {
        "proposals": proposals_json(ch.proposals),
        "confirmed": ch.confirmed.to_json(ctx.month.mmyyyy),
        "activity_check": {"erp_rows": act.rows, "differences_vs_export": act.differences},
    })
    write_json(ctx.out_file("review", "json"), review)
    statuses = [filing.status, alloc["status"], journal["status"]]
    status = "BLOCKED" if "BLOCKED" in statuses else ("REVIEW" if "REVIEW" in statuses else "OK")
    msgs.append(f"{ctx.month}: filing {filing.status}, {filing.summary['lines']} lines, "
                f"allocation {alloc['status']}, {journal['count']} journal entries")
    if guide:
        from .reporting.guide import build_guide
        g = build_guide(ctx)
        msgs.append(g.message)
        if g.exit_code:
            return MonthResult(2, status, ctx.out, msgs)
    return MonthResult(0 if status == "OK" else 2, status, ctx.out, msgs)


def publish_samples(src: Path, dest: Path) -> list[str]:
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    copied = []
    for path in sorted(src.iterdir()):
        if path.suffix in (".csv", ".xlsx", ".json", ".pdf"):
            shutil.copy2(path, dest / path.name)
            copied.append(path.name)
    return copied


def demo_months() -> list[tuple[Month, dt.date]]:
    return [(Month(2026, 10), dt.date(2026, 11, 3)), (Month(2026, 11), dt.date(2026, 12, 10))]
