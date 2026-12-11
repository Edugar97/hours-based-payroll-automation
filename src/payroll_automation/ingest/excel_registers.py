"""Read the Excel payroll registers (administrative and security staff).

The TOTAL block is read with its formulas (openpyxl without ``data_only``): a SUM with a fixed
range that stops before the last data row is reported (validation 6). The amounts used
downstream always come from every data row, never from the TOTAL block.
"""

from __future__ import annotations

import re
from decimal import Decimal
from pathlib import Path

from openpyxl import load_workbook

from ..money import ZERO, to_decimal
from .registers import EXCEL_MONEY, Register, RegisterError, RegisterRow, parse_header

RE_SUM = re.compile(r"^=SUM\(([A-Z]+)(\d+):([A-Z]+)(\d+)\)$", re.I)


def read_excel_register(path: Path) -> Register:
    wb = load_workbook(path, data_only=False)
    ws = wb.worksheets[0]
    header_text = "\n".join(str(ws.cell(row=r, column=1).value or "") for r in range(1, 6))
    kind, start, end, generated = parse_header(header_text, path)
    header_row = next((r for r in range(1, 30) if ws.cell(row=r, column=1).value == "employee_id"), None)
    if header_row is None:
        raise RegisterError(f"{path.name}: header row with employee_id not found")
    header = [str(c.value).strip() if c.value is not None else "" for c in ws[header_row]]
    missing = [c for c in ["employee_id", "name", "cost_center_legacy", *EXCEL_MONEY] if c not in header]
    if missing:
        raise RegisterError(f"{path.name}: missing columns {missing}")
    idx = {c: header.index(c) + 1 for c in header if c}
    rows: list[RegisterRow] = []
    formulas: dict[str, str] = {}
    first = header_row + 1
    last = header_row
    r = first
    while r <= ws.max_row:
        first_cell = ws.cell(row=r, column=1).value
        if first_cell in (None, ""):
            r += 1
            continue
        if str(first_cell).strip().upper() == "TOTAL":
            for c in EXCEL_MONEY:
                v = ws.cell(row=r, column=idx[c]).value
                if isinstance(v, str) and v.startswith("="):
                    formulas[c] = v
            break
        values = {c: to_decimal(ws.cell(row=r, column=idx[c]).value).quantize(Decimal("0.01")) for c in EXCEL_MONEY}
        rows.append(RegisterRow(
            employee_id=str(first_cell).strip(), name=str(ws.cell(row=r, column=idx["name"]).value or ""),
            values=values, cost_center_legacy=str(ws.cell(row=r, column=idx["cost_center_legacy"]).value or ""),
        ))
        last = r
        r += 1
    # what the spreadsheet would display in its TOTAL block
    printed: dict[str, Decimal] = {}
    for c, f in formulas.items():
        m = RE_SUM.match(f.replace(" ", ""))
        if not m:
            continue
        lo, hi = int(m.group(2)), int(m.group(4))
        printed[c] = sum((to_decimal(ws.cell(row=i, column=idx[c]).value) for i in range(lo, hi + 1)), ZERO)
    wb.close()
    return Register(path=path, kind=kind, period_start=start, period_end=end, generated=generated, rows=rows,
                    printed_total={k: v.quantize(Decimal("0.01")) for k, v in printed.items()}, fmt="xlsx",
                    total_formulas=formulas, first_data_row=first, last_data_row=last)


def fixed_range_issues(reg: Register) -> list[str]:
    """Validation 6: SUM formulas in the TOTAL block that do not cover every data row."""
    issues = []
    for col, f in reg.total_formulas.items():
        m = RE_SUM.match(f.replace(" ", ""))
        if not m:
            issues.append(f"{col}: TOTAL is not a plain SUM ({f})")
            continue
        lo, hi = int(m.group(2)), int(m.group(4))
        if lo > reg.first_data_row or hi < reg.last_data_row:
            issues.append(f"{col}: {f} covers rows {lo}-{hi}, data rows are {reg.first_data_row}-{reg.last_data_row}")
    return issues
