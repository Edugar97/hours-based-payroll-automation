"""Validations 1, 2, 3, 6, 7: discovery of the month's inputs."""

import datetime as dt
import json
import shutil
from decimal import Decimal

from typer.testing import CliRunner

from payroll_automation.cli import app
from payroll_automation.config import DEFAULT_DATA, Context, Params
from payroll_automation.ingest.discovery import discover
from payroll_automation.ingest.pdf_registers import read_pdf_register
from payroll_automation.journal.entries import build_entries

from ..conftest import NOV, OCT, load_generator, make_ctx

runner = CliRunner()


def nov_discovery(data=DEFAULT_DATA, out=None):
    ctx = Context(NOV, Params.load(), data_dir=data, as_of=dt.date(2026, 12, 10))
    if out:
        ctx.out_root = out
    return discover(ctx)


# 1 ------------------------------------------------------------------ period
def test_register_of_another_period_is_discarded():
    d = nov_discovery()
    reasons = {x["file"].split("/")[-1]: x["reason"] for x in d.discarded}
    assert "2026-10-01 to 2026-10-31" in reasons["LAB operators payroll (copy).pdf"]
    assert d.registers["LAB"].path.name == "LAB operators payroll November 2026.pdf"


def test_mandatory_input_only_from_another_period_stops_with_code_2(data_copy, tmp_path):
    (data_copy / "2026-11" / "inbox" / "LAB operators payroll November 2026.pdf").unlink()
    d = nov_discovery(data_copy)
    assert d.exit_code == 2
    assert any("replace it" in e and "LAB operators payroll (copy).pdf" in e for e in d.errors)
    res = runner.invoke(app, ["discover", "-m", "2026-11", "--as-of", "2026-12-10", "--data-dir", str(data_copy),
                              "--out", str(tmp_path / "out")])
    assert res.exit_code == 2


# 2 -------------------------------------------------------------- duplicates
def test_latest_generated_version_is_used():
    d = nov_discovery()
    chosen = next(r for r in d.field_spu if r.cut == dt.date(2026, 11, 5))
    assert chosen.path.name.endswith("FINAL (2).pdf")
    assert chosen.generated == dt.datetime(2026, 11, 6, 16, 5)
    assert any("older version" in x["reason"] for x in d.discarded)
    row = next(r for r in chosen.rows if r.employee_id == "990034")
    assert row["bonus"] != Decimal("150.00")  # the old version's wrong bonus is not used


# 3 ----------------------------------------------------------- printed totals
def test_rows_that_do_not_add_up_to_the_printed_total_stop(data_copy):
    gen = load_generator()
    g = gen.Generator(42, data_copy)
    path = data_copy / "2026-11" / "inbox" / "Field crew register to 2026-11-19.pdf"
    reg = read_pdf_register(path)
    rows = [{"employee_id": r.employee_id, "name": r.name, "hours_lab": r.hours["LAB"], "hours_grh": r.hours["GRH"],
             "hours_nur": r.hours["NUR"], **r.values} for r in reg.rows]
    g.write_pdf(path, "FIELD CREW", reg.period_start, reg.period_end, reg.generated, rows, total_delta=Decimal("0.01"))
    d = nov_discovery(data_copy)
    assert d.exit_code == 2
    assert any("printed TOTAL does not match" in e for e in d.errors)


def test_printed_totals_match_on_the_committed_registers():
    d = nov_discovery()
    for reg in [*d.registers.values(), *d.field_spu]:
        if reg.fmt == "pdf":
            assert reg.total_mismatches() == []


# 6 ------------------------------------------------- fixed-range formulas
def test_fixed_range_total_is_reported_and_every_row_is_used():
    d = nov_discovery()
    assert any("fixed ranges" in w for w in d.warnings)
    admin = d.registers["ADMIN"]
    assert admin.printed_total["total"] < admin.column_sum("total")  # the block misses the new row
    entries = {e.key: e for e in build_entries(d, NOV, Params.load())}
    net = sum(r["net_pay"] + r["advances"] - r["per_diem"] for r in admin.rows)
    assert entries["ADMIN"].debit == net  # includes the hire's row


# 7 ----------------------------------------------- legacy cost centre vs columns
def test_cost_center_difference_warns_and_columns_win():
    d = nov_discovery()
    assert any("990063" in w and "legacy cost centre ADM" in w for w in d.warnings)
    entries = {e.key: e for e in build_entries(d, NOV, Params.load())}
    assert "NUR" in entries["ADMIN"].by_area()


def test_review_json_lists_choices_and_discards(demo_out):
    review = json.loads((demo_out / "2026-11" / "review_112026.json").read_text(encoding="utf-8"))
    assert len(review["selected"]) == 8 and len(review["discarded"]) == 3
    assert all(":" not in s["file"] for s in review["selected"])  # relative paths only


def test_october_run_ignores_november_registers(tmp_path):
    ctx = make_ctx(OCT, DEFAULT_DATA, tmp_path)
    d = discover(ctx)
    assert [r.cut for r in d.field_journal] == [dt.date(2026, 10, 8), dt.date(2026, 10, 22)]
    shutil.rmtree(tmp_path, ignore_errors=True)
