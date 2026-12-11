"""Read the PDF payroll registers (laboratory, greenhouse & nursery, field crew)."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from pathlib import Path

import pdfplumber

from ..money import ZERO
from .registers import HOURS_COLUMNS, MONEY_COLUMNS, Register, RegisterError, RegisterRow, parse_header

COLUMNS = ["employee_id", "name", "hours_lab", "hours_grh", "hours_nur", *MONEY_COLUMNS]


def _num(text: str | None, source: Path, col: str) -> Decimal | None:
    t = (text or "").replace(",", "").strip()
    if t == "":
        return None
    try:
        return Decimal(t).quantize(Decimal("0.01"))
    except InvalidOperation as exc:
        raise RegisterError(f"{source.name}: {col} is not a number: {text!r}") from exc


def read_pdf_register(path: Path) -> Register:
    with pdfplumber.open(path) as pdf:
        text = "\n".join(page.extract_text() or "" for page in pdf.pages)
        tables = [t for page in pdf.pages for t in page.extract_tables()]
    kind, start, end, generated = parse_header(text, path)
    rows: list[RegisterRow] = []
    printed: dict[str, Decimal] = {}
    for table in tables:
        for raw in table:
            cells = [(c or "").replace("\n", " ").strip() for c in raw]
            if not any(cells):
                continue
            if cells[0].replace(" ", "_").startswith("employee"):
                continue  # header row (repeated on every page)
            if len(cells) != len(COLUMNS):
                raise RegisterError(f"{path.name}: expected {len(COLUMNS)} columns, found {len(cells)}")
            if cells[0].upper() == "TOTAL":
                printed = {c: _num(v, path, c) or ZERO for c, v in zip(COLUMNS[2:], cells[2:], strict=True)}
                continue
            values = {c: _num(v, path, c) or ZERO for c, v in zip(COLUMNS[5:], cells[5:], strict=True)}
            hours = {a: _num(cells[COLUMNS.index(col)], path, col) for a, col in HOURS_COLUMNS.items()}
            rows.append(RegisterRow(employee_id=cells[0], name=cells[1], values=values, hours=hours))
    if not printed:
        raise RegisterError(f"{path.name}: printed TOTAL row not found")
    return Register(path=path, kind=kind, period_start=start, period_end=end, generated=generated, rows=rows,
                    printed_total=printed, fmt="pdf")
