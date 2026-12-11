"""Pick and validate the month's input files from the HR "inbox" (section 4.9).

Every decision is written to ``review_MMYYYY.json``: the files chosen, the files discarded (with
the reason), warnings, errors and the decisions that need a person.
"""

from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path

from openpyxl import load_workbook

from ..config import AREAS, Context, Month, catorcena_cuts
from ..money import to_decimal
from .excel_registers import fixed_range_issues, read_excel_register
from .pdf_registers import read_pdf_register
from .registers import KIND_LABEL, Register, RegisterError

MONTHLY_KINDS = ("LAB", "GNO", "ADMIN", "SECURITY")


@dataclass
class Discovery:
    month: Month
    registers: dict[str, Register] = field(default_factory=dict)  # monthly kinds
    field_spu: list[Register] = field(default_factory=list)  # cut-off in the month
    field_journal: list[Register] = field(default_factory=list)  # new since last month's entries, <= as-of
    erp_path: Path | None = None
    export_path: Path | None = None
    last_field_cut: dt.date | None = None
    selected: list[dict] = field(default_factory=list)
    discarded: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    decisions: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def exit_code(self) -> int:
        return 2 if self.errors else 0


def rel(path: Path, base: Path) -> str:
    try:
        return path.resolve().relative_to(base.resolve().parent).as_posix()
    except ValueError:
        return path.name


def last_recorded_cut(ctx: Context) -> dt.date | None:
    prev = ctx.month.prev()
    path = ctx.prev_out / f"journal_summary_{prev.mmyyyy}.json"
    if not path.exists():
        return None
    with open(path, encoding="utf-8") as fh:
        value = json.load(fh).get("last_field_cut")
    return dt.date.fromisoformat(value) if value else None


def _read(path: Path) -> Register | None:
    if path.suffix.lower() == ".pdf":
        return read_pdf_register(path)
    if path.suffix.lower() == ".xlsx" and not path.name.startswith("activities_export"):
        return read_excel_register(path)
    return None


def discover(ctx: Context) -> Discovery:
    month, base = ctx.month, ctx.data_dir
    d = Discovery(month=month, last_field_cut=last_recorded_cut(ctx))
    as_of = ctx.effective_as_of
    candidates: dict[tuple, list[Register]] = {}

    def discard(path: Path, reason: str):
        d.discarded.append({"file": rel(path, base), "reason": reason})

    inboxes = [(ctx.inbox, True), (ctx.inbox_for(month.next()), False)]
    for inbox, own in inboxes:
        if not inbox.exists():
            if own:
                d.errors.append(f"inbox not found: {rel(inbox, base)}")
            continue
        for path in sorted(inbox.iterdir()):
            if path.is_dir():
                continue
            name = path.name
            if name.startswith("erp_extract_") and path.suffix == ".json":
                if own:
                    _check_extract(d, path, month, base)
                continue
            if name.startswith("activities_export_"):
                if own:
                    if month.mmyyyy in name:
                        d.export_path = path
                        d.selected.append({"role": "legacy activity export", "file": rel(path, base),
                                           "detail": "compared with the ERP (validation 4)"})
                    else:
                        discard(path, f"activity export of another period (expected {month.mmyyyy})")
                continue
            try:
                reg = _read(path)
            except RegisterError as exc:
                if own:
                    discard(path, f"unreadable register: {exc}")
                continue
            if reg is None:
                if own:
                    discard(path, "not a recognised input file")
                continue
            if reg.kind == "FIELD":
                cut = reg.cut
                in_month = month.contains(cut) and own
                for_journal = (d.last_field_cut is None or cut > d.last_field_cut) and cut <= as_of
                if in_month or for_journal:
                    candidates.setdefault(("FIELD", cut), []).append(reg)
                elif own:
                    discard(path, f"field-crew period to {cut} is neither in {month} nor pending for "
                                  f"journal entries (last recorded {d.last_field_cut}, as-of {as_of})")
                continue
            if not own:
                continue
            if reg.period_start != month.first or reg.period_end != month.last:
                discard(path, f"{KIND_LABEL[reg.kind]} register for {reg.period_start} to {reg.period_end}, "
                              f"not {month.first} to {month.last}")
                continue
            candidates.setdefault((reg.kind, None), []).append(reg)

    # validation 2: duplicated versions -> the most recent "Generated" (then file date)
    chosen: dict[tuple, Register] = {}
    for key, regs in candidates.items():
        regs = sorted(regs, key=lambda r: (r.generated, r.path.stat().st_mtime))
        pick = regs[-1]
        chosen[key] = pick
        for other in regs[:-1]:
            discard(other.path, f"older version (Generated {other.generated:%Y-%m-%d %H:%M}); "
                                f"used {pick.path.name} (Generated {pick.generated:%Y-%m-%d %H:%M})")
        if len(regs) > 1:
            d.notes.append(f"{pick.label}: {len(regs)} versions found, used the latest Generated")

    for key, reg in sorted(chosen.items(), key=lambda kv: (kv[0][0], str(kv[0][1]))):
        kind, cut = key
        # validation 3: rows must add up to the printed TOTAL
        if reg.fmt == "pdf":
            mism = reg.total_mismatches()
            if mism:
                d.errors.append(f"{reg.path.name}: printed TOTAL does not match the rows: " + "; ".join(mism))
        else:
            issues = fixed_range_issues(reg)  # validation 6
            if issues:
                d.warnings.append(f"{reg.path.name}: the TOTAL block uses fixed ranges that leave out data rows "
                                  f"({len(issues)} columns, e.g. {issues[0]}). Downstream steps use every row.")
        if kind == "FIELD":
            roles = []
            if month.contains(cut):
                d.field_spu.append(reg)
                roles.append("SPU (cut-off in month)")
            if (d.last_field_cut is None or cut > d.last_field_cut) and cut <= as_of:
                d.field_journal.append(reg)
                roles.append("journal entry")
            d.selected.append({"role": f"field-crew register to {cut}", "file": rel(reg.path, base),
                               "detail": ", ".join(roles) + f"; Generated {reg.generated:%Y-%m-%d %H:%M}"})
        else:
            d.registers[kind] = reg
            d.selected.append({"role": f"{KIND_LABEL[kind]} register", "file": rel(reg.path, base),
                               "detail": f"{len(reg.rows)} rows; Generated {reg.generated:%Y-%m-%d %H:%M}"})

    # mandatory inputs
    for kind in MONTHLY_KINDS:
        if kind not in d.registers:
            other = [x for x in d.discarded if KIND_LABEL[kind] in x["reason"]]
            hint = f" Only another period was found ({other[0]['file']}): replace it with the {month} file." if other else ""
            d.errors.append(f"missing {KIND_LABEL[kind]} register for {month}.{hint}")
    expected = catorcena_cuts(ctx.params.anchor_cut, month.first, month.last)
    got = {r.cut for r in d.field_spu}
    for cut in expected:
        if cut not in got:
            d.errors.append(f"missing field-crew register to {cut} (cut-off in {month})")
    if d.erp_path is None:
        d.errors.append(f"missing ERP activity extract for {month} (erp_extract_{month.mmyyyy}.json)")

    # validation 7: legacy cost centre vs the area columns of the admin register
    for kind in ("ADMIN", "SECURITY"):
        reg = d.registers.get(kind)
        if not reg:
            continue
        for row in reg.rows:
            areas = [a for a in AREAS if row[a] > 0]
            if row.cost_center_legacy and areas and row.cost_center_legacy not in areas:
                d.warnings.append(f"{reg.path.name}: {row.employee_id} {row.name}: legacy cost centre "
                                  f"{row.cost_center_legacy} differs from the area columns ({', '.join(areas)}); "
                                  f"the columns are used")
    d.field_spu.sort(key=lambda r: r.cut)
    d.field_journal.sort(key=lambda r: r.cut)
    return d


def _check_extract(d: Discovery, path: Path, month: Month, base: Path):
    try:
        with open(path, encoding="utf-8") as fh:
            params = json.load(fh).get("params", {})
    except (OSError, ValueError) as exc:
        d.discarded.append({"file": rel(path, base), "reason": f"unreadable ERP extract: {exc}"})
        return
    if params.get("date_from") == month.first.isoformat() and params.get("date_to") == month.last.isoformat():
        d.erp_path = path
        d.selected.append({"role": "ERP activity extract", "file": rel(path, base),
                           "detail": f"operator_hours_report {params.get('date_from')} to {params.get('date_to')}"})
    else:
        d.discarded.append({"file": rel(path, base),
                            "reason": f"ERP extract for {params.get('date_from')} to {params.get('date_to')}, "
                                      f"not the calendar month {month}"})


# ---------------------------------------------------------------- shared tables

def load_legacy_percentages(path: Path) -> dict[str, dict]:
    """Legacy split table: employee_id -> {"weights": {area: Fraction}, "note": str}."""
    if not path.exists():
        return {}
    wb = load_workbook(path, read_only=True)
    rows = list(wb.worksheets[0].iter_rows(values_only=True))
    wb.close()
    header = [str(h) for h in rows[0]]
    out = {}
    for r in rows[1:]:
        d = dict(zip(header, r, strict=False))
        if not d.get("employee_id"):
            continue
        weights = {a: Fraction(str(to_decimal(d.get(a) or 0))) / 100 for a in AREAS}
        out[str(d["employee_id"])] = {"weights": {a: w for a, w in weights.items() if w},
                                      "note": str(d.get("note") or "")}
    return out


def load_contracts(path: Path) -> dict[str, dict]:
    if not path.exists():
        return {}
    wb = load_workbook(path, read_only=True)
    rows = list(wb.worksheets[0].iter_rows(values_only=True))
    wb.close()
    header = [str(h) for h in rows[0]]
    out = {}
    for r in rows[1:]:
        d = {k: ("" if v is None else v) for k, v in zip(header, r, strict=False)}
        if d.get("employee_id"):
            d["employee_id"] = str(d["employee_id"])
            d["hire_date"] = dt.date.fromisoformat(str(d["hire_date"])[:10]) if d.get("hire_date") else None
            out[d["employee_id"]] = d
    return out


def review_payload(d: Discovery, ctx: Context, extra: dict | None = None) -> dict:
    payload = {
        "period": ctx.month.mmyyyy,
        "as_of": ctx.effective_as_of.isoformat(),
        "last_field_cut_recorded": d.last_field_cut.isoformat() if d.last_field_cut else None,
        "selected": d.selected,
        "discarded": d.discarded,
        "warnings": d.warnings,
        "errors": d.errors,
        "decisions": d.decisions,
        "notes": d.notes,
        "exit_code": d.exit_code,
    }
    if extra:
        payload.update(extra)
    return payload


def write_json(path: Path, payload: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2, default=str)
        fh.write("\n")
    return path
