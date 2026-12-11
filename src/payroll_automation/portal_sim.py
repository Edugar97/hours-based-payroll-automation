"""Simulate the per-person contribution detail the SPU portal returns after an upload.

Rates come from config/params.yaml. ISSS and INCAF use a base capped at 1,000.00 per person; AFP
uses the full base (salary + additional pay). Documented simplification: a line with code 12
(employer contribution during an ISSS subsidy) only carries the employer AFP contribution.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font

from .config import Month, Params
from .filing.spu_csv import read_csv
from .money import ZERO, round_money, to_decimal

DETAIL_COLUMNS = ["employee_document", "employee_isss_number", "pension_institution", "name", "salary",
                  "additional_pay", "days", "code1", "code2", "isss_employee", "isss_employer", "incaf",
                  "afp_employee", "afp_employer"]


@dataclass
class DetailLine:
    employee_document: str
    employee_isss_number: str
    pension_institution: str
    name: str
    salary: Decimal
    additional_pay: Decimal
    days: int
    code1: str
    code2: str
    isss_employee: Decimal
    isss_employer: Decimal
    incaf: Decimal
    afp_employee: Decimal
    afp_employer: Decimal

    @property
    def base(self) -> Decimal:
        return self.salary + self.additional_pay


def simulate(csv_path: Path, params: Params) -> list[DetailLine]:
    cap_isss = to_decimal(str(params["isss"]["base_cap"]))
    cap_incaf = to_decimal(str(params["incaf"]["base_cap"]))
    out = []
    for c in read_csv(csv_path):
        salary, additional = to_decimal(c[13]), to_decimal(c[14])
        base = salary + additional
        name = " ".join(x for x in (c[8], c[9], c[10], c[11]) if x)
        subsidy = "12" in (c[19], c[20])
        if subsidy:
            isss_e = isss_r = incaf = afp_e = ZERO
        else:
            isss_e = round_money(min(base, cap_isss) * params.rate("isss", "employee_rate"))
            isss_r = round_money(min(base, cap_isss) * params.rate("isss", "employer_rate"))
            incaf = round_money(min(base, cap_incaf) * params.rate("incaf", "employer_rate"))
            afp_e = round_money(base * params.rate("afp", "employee_rate"))
        afp_r = round_money(base * params.rate("afp", "employer_rate"))
        out.append(DetailLine(c[4], c[6], c[7], name, salary, additional, int(c[16]), c[19], c[20],
                              isss_e, isss_r, incaf, afp_e, afp_r))
    return out


def write_detail(path: Path, lines: list[DetailLine], month: Month) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "DETAIL"
    ws.append(DETAIL_COLUMNS)
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for ln in lines:
        ws.append([getattr(ln, c) if not isinstance(getattr(ln, c), Decimal) else float(getattr(ln, c))
                   for c in DETAIL_COLUMNS])
    ws.append([])
    ws.append([f"Simulated SPU portal detail for {month.mmyyyy} (synthetic)"])
    wb.properties.creator = "payroll-automation"
    wb.properties.lastModifiedBy = "payroll-automation"
    wb.properties.created = wb.properties.modified = dt.datetime(2026, 1, 1)
    wb.save(path)
    return path


def read_detail(path: Path) -> list[DetailLine]:
    wb = load_workbook(path, read_only=True, data_only=True)
    rows = list(wb.worksheets[0].iter_rows(values_only=True))
    wb.close()
    header = list(rows[0])
    out = []
    for r in rows[1:]:
        if not r or not r[0] or len(r) < len(DETAIL_COLUMNS) or r[1] is None:
            continue
        d = dict(zip(header, r, strict=False))
        money = {k: round_money(to_decimal(d[k])) for k in ("salary", "additional_pay", "isss_employee",
                                                             "isss_employer", "incaf", "afp_employee",
                                                             "afp_employer")}
        out.append(DetailLine(str(d["employee_document"]), str(d["employee_isss_number"]),
                              str(d["pension_institution"]), str(d["name"]), money["salary"],
                              money["additional_pay"], int(d["days"]), str(d["code1"]).zfill(2),
                              str(d["code2"]).zfill(2), money["isss_employee"], money["isss_employer"],
                              money["incaf"], money["afp_employee"], money["afp_employer"]))
    return out
