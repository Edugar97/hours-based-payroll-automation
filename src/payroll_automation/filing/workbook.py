"""The monthly filing book (section 4.10).

Sheets: PARAMS, EMPLOYEES (master data, month inputs and Excel formulas that compute salary,
additional pay, days and codes, so accounting can audit every line), CONTROL and SOURCES.
The book of one month is the base of the next: IDs, institution, base salary, method and
whether the person is still active.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from ..config import Month, Params
from ..money import to_decimal
from .rules import Employee, FilingLine

FIXED_TS = dt.datetime(2026, 1, 1, 0, 0, 0)

MASTER = ["employee_id", "dui", "isss_number", "institution", "first_name", "second_name", "first_surname",
          "second_surname", "married_surname", "group", "method", "base_salary", "active", "hire_date",
          "termination_date", "subsidy"]
INPUTS = ["amount", "admin_salary", "admin_additional", "hire_in_month", "hire_days", "termination_in_month",
          "minutes", "premiums"]
FORMULAS = ["salary", "additional_pay", "days", "code1", "code2", "status"]
COLUMNS = MASTER + INPUTS + FORMULAS
COL = {name: get_column_letter(i + 1) for i, name in enumerate(COLUMNS)}

PARAM_CELLS = {  # PARAMS!B<row>
    "min_monthly_wage": 2,
    "days_in_month": 3,
    "subsidy_declared_amount": 4,
    "hourly_rate": 5,
    "spu_daily_hours": 6,
    "period": 7,
}


def _ref(name: str) -> str:
    return f"PARAMS!$B${PARAM_CELLS[name]}"


def formulas(r: int) -> dict[str, str]:
    c = {k: f"{v}{r}" for k, v in COL.items()}
    method, amount, base = c["method"], c["amount"], c["base_salary"]
    days, minw, subsidy = _ref("days_in_month"), _ref("min_monthly_wage"), _ref("subsidy_declared_amount")
    return {
        "salary": f'=IF({method}="SUBSIDY",{subsidy},IF({method}="ADMIN",{c["admin_salary"]},'
                  f"IF({amount}>={base},{base},{amount})))",
        "additional_pay": f'=IF({method}="SUBSIDY",0,IF({method}="ADMIN",{c["admin_additional"]},'
                          f"IF({amount}>={base},ROUND({amount}-{base},2),0)))",
        "days": f'=IF({method}="SUBSIDY",{days},IF({method}="ADMIN",IF({c["hire_in_month"]},{c["hire_days"]},{days}),'
                f"IF({amount}>={base},{days},MAX(1,INT({amount}/({minw}/{days}))-1))))",
        "code1": f'=IF({method}="SUBSIDY","12",IF({method}="ADMIN",IF({c["hire_in_month"]},"05",'
                 f'IF({c["admin_additional"]}>0,"02","01")),IF({amount}>={base},IF({amount}-{base}>0,"02","01"),"05")))',
        "code2": f'=IF({method}="SUBSIDY","00",IF({c["termination_in_month"]},"07",IF({c["hire_in_month"]},"08","00")))',
        "status": f'=IF(OR({c["isss_number"]}="000000000",{c["isss_number"]}="",{c["institution"]}=""),"BLOCKED","OK")',
    }


def _cell(v):
    if isinstance(v, Decimal):
        return float(v)
    return v


def write_book(path: Path, month: Month, params: Params, employees: list[Employee],
               lines: list[FilingLine] | None, control: dict, sources: list[dict]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ps = wb.active
    ps.title = "PARAMS"
    ps.append(["parameter", "value"])
    ps.append(["min_monthly_wage", float(params.min_wage)])
    ps.append(["days_in_month", month.days])
    ps.append(["subsidy_declared_amount", float(params.subsidy_amount)])
    ps.append(["hourly_rate", float(params.hourly_rate)])
    ps.append(["spu_daily_hours", int(params["spu_daily_hours"])])
    ps.append(["period", month.mmyyyy])
    ps.append(["company_name", params.company_name])

    ws = wb.create_sheet("EMPLOYEES")
    ws.append(COLUMNS)
    head = Font(bold=True)
    for cell in ws[1]:
        cell.font = head
    calc = PatternFill("solid", fgColor="EEF3F8")
    by_id = {ln.employee.employee_id: ln for ln in (lines or [])}
    for i, emp in enumerate(employees, start=2):
        row = {
            "employee_id": emp.employee_id, "dui": emp.dui, "isss_number": emp.isss_number,
            "institution": emp.institution, "first_name": emp.first_name, "second_name": emp.second_name,
            "first_surname": emp.first_surname, "second_surname": emp.second_surname,
            "married_surname": emp.married_surname, "group": emp.group, "method": emp.method,
            "base_salary": emp.base_salary, "active": emp.active,
            "hire_date": emp.hire_date.isoformat() if emp.hire_date else "",
            "termination_date": emp.termination_date.isoformat() if emp.termination_date else "",
            "subsidy": emp.subsidy,
        }
        ln = by_id.get(emp.employee_id)
        if ln:
            inp = ln.inputs
            row.update({
                "amount": inp.amount, "admin_salary": inp.admin_salary, "admin_additional": inp.admin_additional,
                "hire_in_month": bool(inp.hire_date),
                "hire_days": (month.last - inp.hire_date).days + 1 if inp.hire_date else 0,
                "termination_in_month": bool(inp.termination_date), "minutes": inp.minutes,
                "premiums": inp.premiums,
            })
            row.update(formulas(i))
        for name in COLUMNS:
            if name in row:
                cell = ws[f"{COL[name]}{i}"]
                cell.value = _cell(row[name])
                if name in FORMULAS:
                    cell.fill = calc
    ws.freeze_panes = "B2"

    cs = wb.create_sheet("CONTROL")
    cs.append(["item", "value"])
    for k, v in control.items():
        cs.append([k, v if not isinstance(v, list | dict) else str(v)])

    ss = wb.create_sheet("SOURCES")
    ss.append(["role", "file", "detail"])
    for s in sources:
        ss.append([s.get("role", ""), s.get("file", ""), s.get("detail", "")])

    for sheet in wb.worksheets:
        for col in sheet.columns:
            letter = col[0].column_letter
            sheet.column_dimensions[letter].width = min(40, max(10, max(len(str(c.value or "")) for c in col[:30]) + 2))
    wb.properties.creator = "payroll-automation"
    wb.properties.lastModifiedBy = "payroll-automation"
    wb.properties.created = FIXED_TS
    wb.properties.modified = FIXED_TS
    wb.save(path)
    return path


def _date(v) -> dt.date | None:
    if v in (None, ""):
        return None
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    return dt.date.fromisoformat(str(v)[:10])


def read_book(path: Path) -> tuple[Month, list[Employee]]:
    """Master data of a book, with ``active`` already resolved for the following month."""
    wb = load_workbook(path, read_only=True, data_only=False)
    params = {r[0]: r[1] for r in wb["PARAMS"].iter_rows(min_row=2, values_only=True)}
    month = Month.parse(str(params["period"]))
    rows = list(wb["EMPLOYEES"].iter_rows(values_only=True))
    header = list(rows[0])
    out = []
    for r in rows[1:]:
        if not r or r[0] in (None, ""):
            continue
        d = dict(zip(header, r, strict=False))
        term = _date(d.get("termination_date"))
        active = bool(d.get("active")) and not (term and term <= month.last)
        out.append(Employee(
            employee_id=str(d["employee_id"]), dui=str(d.get("dui") or ""),
            isss_number=str(d.get("isss_number") or ""), institution=str(d.get("institution") or ""),
            first_name=str(d.get("first_name") or ""), second_name=str(d.get("second_name") or ""),
            first_surname=str(d.get("first_surname") or ""), second_surname=str(d.get("second_surname") or ""),
            married_surname=str(d.get("married_surname") or ""), group=str(d["group"]), method=str(d["method"]),
            base_salary=to_decimal(d["base_salary"]).quantize(Decimal("0.01")), active=active,
            hire_date=_date(d.get("hire_date")), termination_date=term, subsidy=bool(d.get("subsidy")),
        ))
    wb.close()
    return month, out
