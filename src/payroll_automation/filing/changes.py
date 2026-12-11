"""Changes of the month (section 4.5): the system proposes, a person confirms.

* Hires: in a register or in the contracts file but not in last month's book. They need an ISSS
  number (9 digits) and a pension institution (COF or MAX). Missing data is never invented: the
  line goes out with 000000000 and the filing is BLOCKED.
* Probable terminations: field crew below the attrition threshold whose last activity is before
  month end (date = last activity), and anybody active last month who is in no register.
* ISSS subsidies: starts, continues or ends.
* Adjustments: administrative staff hired mid-month (days from the hire date, code 05).
"""

from __future__ import annotations

import csv
import datetime as dt
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font

from ..hours import AttritionFlag

PROPOSAL_COLUMNS = ["type", "employee_id", "name", "detail", "proposed", "needs_answer"]


@dataclass
class Proposal:
    type: str  # HIRE, TERMINATION, SUBSIDY, ADJUSTMENT, AFFILIATION
    employee_id: str
    name: str
    detail: str
    proposed: dict = field(default_factory=dict)
    needs_answer: str = ""


@dataclass
class Confirmed:
    hires: dict[str, dict] = field(default_factory=dict)  # id -> {isss_number, institution, hire_date}
    terminations: dict[str, dt.date] = field(default_factory=dict)
    subsidies: dict[str, str] = field(default_factory=dict)  # id -> starts | continues | ends
    adjustments: set[str] = field(default_factory=set)
    pending: list[str] = field(default_factory=list)

    def to_json(self, period: str) -> dict:
        return {
            "period": period,
            "hires": [{"employee_id": k, **{kk: (vv.isoformat() if isinstance(vv, dt.date) else vv)
                                            for kk, vv in v.items()}} for k, v in sorted(self.hires.items())],
            "terminations": [{"employee_id": k, "date": v.isoformat()} for k, v in sorted(self.terminations.items())],
            "subsidies": [{"employee_id": k, "status": v} for k, v in sorted(self.subsidies.items())],
            "adjustments": sorted(self.adjustments),
            "pending": self.pending,
        }


def termination_proposal(flag: AttritionFlag) -> Proposal:
    return Proposal("TERMINATION", flag.employee_id, flag.name, f"probable termination: {flag.reason}",
                    {"date": flag.last_activity.isoformat() if flag.last_activity else None, "code2": "07"},
                    "confirm termination and date")


def apply_answers(proposals: list[Proposal], answers: dict | None) -> Confirmed:
    """Turn the person's answers into confirmed changes. Unanswered items stay pending."""
    answers = answers or {}
    hires = {h["employee_id"]: h for h in answers.get("hires", []) if h.get("confirmed", True)}
    terms = {t["employee_id"]: t for t in answers.get("terminations", [])}
    subs = {s["employee_id"]: s for s in answers.get("subsidies", [])}
    adjs = {a["employee_id"] for a in answers.get("adjustments", []) if a.get("confirmed", True)}
    c = Confirmed()
    for p in proposals:
        if p.type in ("HIRE", "AFFILIATION"):
            a = hires.get(p.employee_id, {})
            isss, inst = str(a.get("isss_number") or ""), str(a.get("institution") or "")
            hire_date = a.get("hire_date") or p.proposed.get("hire_date")
            valid = len(isss) == 9 and isss.isdigit() and inst in ("COF", "MAX")
            c.hires[p.employee_id] = {"isss_number": isss if valid else "000000000",
                                      "institution": inst if valid else "",
                                      "hire_date": dt.date.fromisoformat(hire_date) if hire_date else None}
            if not valid:
                c.pending.append(f"{p.employee_id} {p.name}: hire without ISSS number / pension institution "
                                 f"-> 000000000, filing BLOCKED until HR provides them")
        elif p.type == "TERMINATION":
            a = terms.get(p.employee_id)
            if a and a.get("confirmed"):
                c.terminations[p.employee_id] = dt.date.fromisoformat(a.get("date") or p.proposed["date"])
            elif a is None:
                c.pending.append(f"{p.employee_id} {p.name}: probable termination not confirmed; declared as active")
        elif p.type == "SUBSIDY":
            a = subs.get(p.employee_id)
            if a:
                c.subsidies[p.employee_id] = a.get("status", "continues")
            else:
                c.subsidies[p.employee_id] = "continues"
                c.pending.append(f"{p.employee_id} {p.name}: subsidy not confirmed; declared as continuing")
        elif p.type == "ADJUSTMENT":
            if p.employee_id in adjs:
                c.adjustments.add(p.employee_id)
            else:
                c.pending.append(f"{p.employee_id} {p.name}: mid-month adjustment not confirmed")
    return c


def write_proposals(path: Path, proposals: list[Proposal]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "PROPOSALS"
    ws.append(PROPOSAL_COLUMNS)
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for p in proposals:
        ws.append([p.type, p.employee_id, p.name, p.detail, json.dumps(p.proposed, default=str), p.needs_answer])
    for col, width in zip("ABCDEF", (14, 12, 34, 90, 40, 40), strict=True):
        ws.column_dimensions[col].width = width
    wb.properties.creator = "payroll-automation"
    wb.properties.lastModifiedBy = "payroll-automation"
    wb.properties.created = wb.properties.modified = dt.datetime(2026, 1, 1)
    wb.save(path)
    return path


def proposals_json(proposals: list[Proposal]) -> list[dict]:
    return [asdict(p) for p in proposals]


def lookup_uploaded_csv(path: Path, dui: str) -> dict | None:
    """Find a person's ISSS number and institution in the SPU file uploaded last month."""
    if not path.exists():
        return None
    with open(path, encoding="utf-8-sig", newline="") as fh:
        for row in csv.reader(fh):
            if len(row) >= 8 and row[4] == dui and row[6] not in ("", "000000000"):
                return {"isss_number": row[6], "institution": row[7]}
    return None
