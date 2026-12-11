from pathlib import Path

import pytest

from payroll_automation.config import Month, Params
from payroll_automation.filing.spu_csv import validate

NOV = Month(2026, 11)
PARAMS = Params.load()
GOOD = "99999999999999,999999999,112026,001,991234567,01,997654321,COF,ANA,MARÍA,PÉREZ,LÓPEZ,,425.00,35.50,0.00,30,8,0,02,00"


def write(tmp_path: Path, text: str, name="112026.csv", bom=False) -> Path:
    p = tmp_path / name
    data = text.encode("utf-8")
    p.write_bytes((b"\xef\xbb\xbf" if bom else b"") + data)
    return p


def test_valid_line_passes(tmp_path):
    assert validate(write(tmp_path, GOOD + "\r\n"), NOV, PARAMS) == []


def replace(field: int, value: str) -> str:
    cols = GOOD.split(",")
    cols[field - 1] = value
    return ",".join(cols)


@pytest.mark.parametrize("line, needle", [
    (GOOD + ",", "trailing comma"),
    (GOOD.rsplit(",", 1)[0], "20 columns"),
    (replace(20, "03"), "observation code 1"),
    (replace(21, "99"), "observation code 2"),
    (replace(17, "31"), "days"),
    (replace(17, "0"), "days"),
    (replace(18, "176"), "hours"),
    (replace(15, "35.5"), "two decimals"),
    (replace(20, "01"), "needs code 02"),
    (replace(16, "10.00"), "vacation"),
    (replace(8, "AFP"), "institution"),
    (replace(9, "Ana"), "upper case"),
    (replace(3, "102026"), "period"),
    (replace(7, "99765432"), "9 digits"),
    (replace(11, "X" * 41), "longer than 40"),
    ('"' + GOOD + '"', "quotes"),
])
def test_validator_catches(tmp_path, line, needle):
    errors = validate(write(tmp_path, line + "\r\n"), NOV, PARAMS)
    assert any(needle in e for e in errors), errors


def test_file_name_and_bom(tmp_path):
    errors = validate(write(tmp_path, GOOD + "\r\n", name="planilla_noviembre_2026_final.csv", bom=True), NOV, PARAMS)
    assert any("should be '112026.csv'" in e for e in errors)
    assert any("longer than 25" in e for e in errors)
    assert any("BOM" in e for e in errors)


def test_generated_files_pass_the_validator(demo_out):
    for month in (Month(2026, 10), NOV):
        assert validate(demo_out / month.iso / f"{month.mmyyyy}.csv", month, PARAMS) == []
