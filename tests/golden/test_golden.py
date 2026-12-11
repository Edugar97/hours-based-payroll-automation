"""Regression: the SPU files of October and November must come out byte for byte as approved.

The golden files were generated only after the independent verification reported 0 differences.
They change only with a new approved rule, written down in docs/decisions.md."""

import hashlib
from pathlib import Path

import pytest
from openpyxl import load_workbook

from payroll_automation.config import DEFAULT_DATA

from ..conftest import load_generator

GOLDEN = Path(__file__).parent


@pytest.mark.parametrize("month, name", [("2026-10", "102026.csv"), ("2026-11", "112026.csv")])
def test_spu_file_is_byte_identical(demo_out, month, name):
    assert (demo_out / month / name).read_bytes() == (GOLDEN / name).read_bytes()


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _cells(path: Path) -> list:
    wb = load_workbook(path, read_only=True)
    out = [(ws.title, list(ws.iter_rows(values_only=True))) for ws in wb.worksheets]
    wb.close()
    return out


def test_generator_is_deterministic_and_matches_the_committed_data(tmp_path):
    gen = load_generator()
    a, b = tmp_path / "a", tmp_path / "b"
    gen.Generator(42, a).run()
    gen.Generator(42, b).run()
    files = sorted(p.relative_to(a) for p in a.rglob("*") if p.is_file())
    assert files == sorted(p.relative_to(b) for p in b.rglob("*") if p.is_file())
    assert files == sorted(p.relative_to(DEFAULT_DATA) for p in DEFAULT_DATA.rglob("*") if p.is_file())
    for rel in files:
        for other in (b, DEFAULT_DATA):
            if rel.suffix == ".xlsx":
                assert _cells(a / rel) == _cells(other / rel), rel
            else:
                assert _digest(a / rel) == _digest(other / rel), rel


def test_a_different_seed_gives_different_data(tmp_path):
    gen = load_generator()
    gen.Generator(7, tmp_path / "s7").run()
    assert _digest(tmp_path / "s7" / "2026-11" / "inbox" / "erp_extract_112026.json") != \
        _digest(DEFAULT_DATA / "2026-11" / "inbox" / "erp_extract_112026.json")
