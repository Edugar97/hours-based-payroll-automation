"""The Single Payroll System (SPU) upload file and its validator.

Structure (public source: see docs/spu-upload-format.md): 21 columns, UTF-8, comma separator,
no header, no quotes, no trailing comma, dot decimal with two decimals, file name MMYYYY.csv
(at most 25 characters).
"""

from __future__ import annotations

import re
from pathlib import Path

from ..config import Month, Params
from ..money import fmt
from .rules import FilingLine

FIELDS = [
    ("employer_document", 14), ("employer_isss_number", 9), ("period", 6), ("workplace_number", 3),
    ("employee_document", 20), ("document_type", 2), ("employee_isss_number", 9), ("pension_institution", 3),
    ("first_name", 40), ("second_name", 40), ("first_surname", 40), ("second_surname", 40),
    ("married_surname", 40), ("salary", 9), ("additional_pay", 9), ("vacation_amount", 9), ("days", 2),
    ("hours", 2), ("vacation_days", 2), ("observation_code_1", 2), ("observation_code_2", 2),
]
USED_CODES = {"01", "02", "05", "06", "07", "08", "12"}
INSTITUTIONS = {"COF", "MAX", "ISP", "ISS"}
DOCUMENT_TYPES = {"01", "02", "03", "04"}
RE_MONEY = re.compile(r"^\d{1,6}\.\d{2}$")
RE_DIGITS = re.compile(r"^\d+$")
GROUP_ORDER = {"LAB": 0, "GNO": 1, "FIELD": 2, "ADMIN": 3, "SECURITY": 4}


def file_name(month: Month) -> str:
    return f"{month.mmyyyy}.csv"


def line_fields(ln: FilingLine, month: Month, params: Params) -> list[str]:
    e = ln.employee
    isss = e.isss_number if (e.isss_number and ln.status != "BLOCKED") else "000000000"
    return [
        params["employer_document"], params["employer_isss_number"], month.mmyyyy, params["workplace_number"],
        e.dui, "01", isss, e.institution,
        e.first_name.upper(), e.second_name.upper(), e.first_surname.upper(), e.second_surname.upper(),
        e.married_surname.upper(),
        fmt(ln.salary), fmt(ln.additional), "0.00", str(ln.days), str(int(params["spu_daily_hours"])), "0",
        ln.code1, ln.code2,
    ]


def sort_lines(lines: list[FilingLine]) -> list[FilingLine]:
    return sorted(lines, key=lambda ln: (GROUP_ORDER.get(ln.employee.group, 9), ln.employee.employee_id))


def write_csv(path: Path, lines: list[FilingLine], month: Month, params: Params) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(",".join(line_fields(ln, month, params)) + "\r\n" for ln in sort_lines(lines))
    data = text.encode("utf-8")
    if params.get("csv_bom"):
        data = b"\xef\xbb\xbf" + data
    path.write_bytes(data)
    return path


def read_csv(path: Path) -> list[list[str]]:
    text = path.read_bytes().decode("utf-8-sig")
    return [ln.split(",") for ln in text.splitlines() if ln]


def validate(path: Path, month: Month, params: Params) -> list[str]:
    """Columns, lengths, formats, allowed codes, days and hours. Returns a list of errors."""
    errors: list[str] = []
    if path.name != file_name(month):
        errors.append(f"file name {path.name!r} should be {file_name(month)!r}")
    if len(path.name) > 25:
        errors.append(f"file name longer than 25 characters: {path.name}")
    raw = path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf") and not params.get("csv_bom"):
        errors.append("file starts with a UTF-8 BOM")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return errors + ["file is not valid UTF-8"]
    if '"' in text:
        errors.append("quotes are not allowed")
    rows = [ln for ln in text.splitlines() if ln.strip()]
    if not rows:
        errors.append("file has no lines")
    hours = str(int(params["spu_daily_hours"]))
    for n, line in enumerate(rows, start=1):
        cols = line.split(",")
        where = f"line {n}"
        if line.endswith(","):
            errors.append(f"{where}: trailing comma")
        if len(cols) != 21:
            errors.append(f"{where}: {len(cols)} columns, expected 21")
            continue
        for (name, maxlen), value in zip(FIELDS, cols, strict=True):
            if len(value) > maxlen:
                errors.append(f"{where}: {name} longer than {maxlen}")
        c = dict(zip([f[0] for f in FIELDS], cols, strict=True))
        for name in ("employer_document", "employer_isss_number", "period", "workplace_number",
                     "employee_document", "employee_isss_number"):
            if not RE_DIGITS.match(c[name]):
                errors.append(f"{where}: {name} must be digits")
        if len(c["employer_document"]) not in (9, 14):
            errors.append(f"{where}: employer document must be a NIT (14) or DUI (9)")
        if len(c["employee_isss_number"]) != 9:
            errors.append(f"{where}: employee ISSS number must have 9 digits")
        if c["period"] != month.mmyyyy:
            errors.append(f"{where}: period {c['period']} is not {month.mmyyyy}")
        if c["document_type"] not in DOCUMENT_TYPES:
            errors.append(f"{where}: document type {c['document_type']} not in catalog")
        if c["pension_institution"] not in INSTITUTIONS:
            errors.append(f"{where}: pension institution {c['pension_institution']!r} not in catalog")
        for name in ("first_name", "first_surname"):
            if not c[name]:
                errors.append(f"{where}: {name} is required")
        for name in ("first_name", "second_name", "first_surname", "second_surname", "married_surname"):
            if c[name] != c[name].upper():
                errors.append(f"{where}: {name} must be upper case")
        for name in ("salary", "additional_pay", "vacation_amount"):
            if not RE_MONEY.match(c[name]):
                errors.append(f"{where}: {name} {c[name]!r} must have a dot and two decimals")
        code1, code2 = c["observation_code_1"], c["observation_code_2"]
        if code1 not in USED_CODES:
            errors.append(f"{where}: observation code 1 {code1!r} not allowed")
        if code2 != "00" and code2 not in USED_CODES:
            errors.append(f"{where}: observation code 2 {code2!r} not allowed")
        if RE_MONEY.match(c["additional_pay"]) and float(c["additional_pay"]) > 0 and "02" not in (code1, code2):
            errors.append(f"{where}: additional pay above 0 needs code 02")
        if c["vacation_amount"] != "0.00" or c["vacation_days"] != "0":
            errors.append(f"{where}: vacation amount and days must be 0")
        if not c["days"].isdigit() or not 1 <= int(c["days"]) <= month.days:
            errors.append(f"{where}: days {c['days']!r} must be between 1 and {month.days}")
        if c["hours"] != hours:
            errors.append(f"{where}: hours {c['hours']!r} must be {hours}")
    return errors
