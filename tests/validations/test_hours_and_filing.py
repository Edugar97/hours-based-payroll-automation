"""Validations 4, 5, 8, 9, 10 and the planted scenarios."""

import json
from decimal import Decimal
from fractions import Fraction

from openpyxl import load_workbook
from typer.testing import CliRunner

from payroll_automation.allocation.contributions import reconcile, resolve_weights
from payroll_automation.cli import app
from payroll_automation.config import DEFAULT_DATA, Params
from payroll_automation.erp.activities import MinutesSummary
from payroll_automation.filing import verify
from payroll_automation.filing.rules import Employee, FilingLine, MonthInput
from payroll_automation.filing.spu_csv import read_csv
from payroll_automation.pipeline import run_month
from payroll_automation.portal_sim import read_detail, write_detail

from ..conftest import NOV, OCT, make_ctx

runner = CliRunner()


def lines_of(out, month):
    s = json.loads((out / month.iso / f"filing_summary_{month.mmyyyy}.json").read_text(encoding="utf-8"))
    return {ln["employee_id"]: ln for ln in s["lines_detail"]}, s


# 4 ---------------------------------------------------------- stale export
def test_stale_export_is_detected_and_erp_used(demo_out, tmp_path):
    args = ["--data-dir", str(DEFAULT_DATA), "--out", str(tmp_path)]
    assert runner.invoke(app, ["extract-activities", "-m", "2026-10", "--validate", *args]).exit_code == 0
    res = runner.invoke(app, ["extract-activities", "-m", "2026-11", "--validate", *args])
    assert res.exit_code == 2
    assert "stale" in res.output
    review = json.loads((demo_out / "2026-11" / "review_112026.json").read_text(encoding="utf-8"))
    assert len(review["activity_check"]["differences_vs_export"]) == 4
    assert any("activities_export_112026.xlsx" in x["file"] for x in review["discarded"])


# 5 ------------------------------------------------- hire without affiliation
def test_hire_without_affiliation_is_blocked_never_invented(october_done):
    data, out = october_done
    result = run_month(make_ctx(NOV, data, out, answers=False), guide=False)
    assert result.exit_code == 2 and result.status == "BLOCKED"
    lines, summary = lines_of(out, NOV)
    assert lines["990068"]["status"] == "BLOCKED"
    row = next(r for r in read_csv(out / "2026-11" / "112026.csv") if r[8] == lines["990068"]["name"].split()[0].upper())
    assert row[6] == "000000000"
    assert summary["status"] == "BLOCKED"


def test_build_filing_exits_2_when_blocked(october_done):
    data, out = october_done
    res = runner.invoke(app, ["build-filing", "-m", "2026-11", "--as-of", "2026-12-10", "--data-dir", str(data),
                              "--out", str(out)])
    assert res.exit_code == 2
    assert "BLOCKED" in res.output


# 8 -------------------------------------------- legacy % vs admin columns
def test_legacy_percentages_that_differ_need_a_decision(demo_out):
    review = json.loads((demo_out / "2026-11" / "review_112026.json").read_text(encoding="utf-8"))
    ids = {d.split()[0] for d in review["decisions"]}
    assert ids == {"990061", "990062"}


def test_admin_split_source_switches_the_weights(october_done):
    data, out = october_done
    raw = dict(Params.load().raw, admin_split_source="legacy_percentages")
    params = Params(raw)
    assert run_month(make_ctx(NOV, data, out, params=params), guide=False).exit_code == 0
    wb = load_workbook(out / "2026-11" / "allocation_112026.xlsx", read_only=True)
    rows = {r[0]: r for r in wb["WEIGHTS"].iter_rows(min_row=2, values_only=True)}
    assert rows["990061"][2] == "legacy percentages"
    assert rows["990061"][3] == 50.0  # LAB 50 % from the legacy table


def test_no_weight_source_is_review():
    e = Employee("990900", "991", "992", "COF", "A", "", "B", "C", "", "GNO", "PAYROLL", Decimal("400"))
    ln = FilingLine(e, MonthInput(), Decimal("400"), Decimal("0"), 30, "01", "00", "OK")
    weights, review, _ = resolve_weights([ln], MinutesSummary({}, {}, {}, {}), {}, {}, "payroll_columns")
    assert review and weights[0].source == "REVIEW"


# 9 ------------------------------------------------- independent verification
def test_independent_check_agrees_with_the_rules(demo_out):
    for m in (OCT, NOV):
        assert verify.compare(demo_out / m.iso / f"book_{m.mmyyyy}.xlsx", demo_out / m.iso / f"{m.mmyyyy}.csv") == []


def test_independent_check_catches_a_changed_line(demo_out, tmp_path):
    src = demo_out / "2026-11" / "112026.csv"
    lines = src.read_bytes().decode("utf-8").split("\r\n")
    cols = lines[0].split(",")
    cols[16] = str(int(cols[16]) - 1)  # one day less
    lines[0] = ",".join(cols)
    tampered = tmp_path / "112026.csv"
    tampered.write_bytes("\r\n".join(lines).encode("utf-8"))
    diffs = verify.compare(demo_out / "2026-11" / "book_112026.xlsx", tampered)
    assert len(diffs) == 1 and "days" in diffs[0]


def test_libreoffice_check_reports_when_absent(demo_out):
    s = json.loads((demo_out / "2026-11" / "filing_summary_112026.json").read_text(encoding="utf-8"))
    assert s["libreoffice"]["status"] in ("skipped", "ok")


# 10 ------------------------------------------ reconciliation and entry balance
def test_portal_detail_matches_csv_and_entries_balance(demo_out):
    a = json.loads((demo_out / "2026-11" / "allocation_summary_112026.json").read_text(encoding="utf-8"))
    assert a["reconciliation"] == [] and a["entry"]["balanced"] and a["entry_matches_detail"]
    j = json.loads((demo_out / "2026-11" / "journal_summary_112026.json").read_text(encoding="utf-8"))
    assert j["count"] == 8 and all(e["balanced"] and e["matches_register"] for e in j["entries"])


def test_reconciliation_reports_what_the_portal_changed(demo_out, tmp_path):
    detail = read_detail(demo_out / "2026-11" / "portal_detail_112026.xlsx")
    detail[3].days = detail[3].days - 2
    path = write_detail(tmp_path / "detail.xlsx", detail, NOV)
    diffs = reconcile(read_detail(path), demo_out / "2026-11" / "112026.csv")
    assert len(diffs) == 1 and "days" in diffs[0] and "update the changes and the book" in diffs[0]


def test_allocation_rounding_goes_to_the_largest_base(demo_out):
    a = json.loads((demo_out / "2026-11" / "allocation_summary_112026.json").read_text(encoding="utf-8"))
    for concept, bases in a["bases"].items():
        amounts = {k: Decimal(v) for k, v in a["amounts"][concept].items()}
        total = Decimal(a["totals"][concept])
        assert sum(amounts.values()) == total
        b = {k: Fraction(v) for k, v in bases.items()}
        exact = {k: Fraction(total) * v / sum(b.values()) for k, v in b.items()}
        assert all(abs(Fraction(amounts[k]) - exact[k]) < 1 for k in b)


# scenarios ---------------------------------------------------------------
def test_scenario_codes(demo_out):
    nov, _ = lines_of(demo_out, NOV)
    oct_, _ = lines_of(demo_out, OCT)
    assert (nov["990038"]["code1"], nov["990038"]["code2"]) == ("05", "07")  # 8: stopped on 12 Nov
    assert (nov["990020"]["code1"], nov["990020"]["salary"]) == ("12", "35.00")  # 9: subsidy continues
    assert (nov["990007"]["code1"], nov["990007"]["days"]) == ("05", 27)  # 10: unpaid days
    assert oct_["990043"]["code2"] == "07" and "990043" not in nov  # 11: inactive the next month
    assert (nov["990068"]["code1"], nov["990068"]["code2"], nov["990068"]["days"]) == ("05", "08", 15)  # 3
    assert len(nov) == 50 and len(oct_) == 50


def test_scenario_subsidy_uses_legacy_split_with_note(demo_out):
    a = json.loads((demo_out / "2026-11" / "allocation_summary_112026.json").read_text(encoding="utf-8"))
    assert any(n.startswith("990020") and "Maternity" in n for n in a["weight_notes"])


def test_scenario_operator_without_printed_hours_warns(demo_out):
    j = json.loads((demo_out / "2026-11" / "journal_summary_112026.json").read_text(encoding="utf-8"))
    assert any("990025" in w and "no printed hours" in w for w in j["warnings"])


def test_scenario_termination_proposed_from_hours(demo_out):
    review = json.loads((demo_out / "2026-11" / "review_112026.json").read_text(encoding="utf-8"))
    t = [p for p in review["proposals"] if p["type"] == "TERMINATION"]
    assert [p["employee_id"] for p in t] == ["990038"] and t[0]["proposed"]["date"] == "2026-11-12"


def test_field_crew_journal_follows_last_months_summary(demo_out):
    j = json.loads((demo_out / "2026-11" / "journal_summary_112026.json").read_text(encoding="utf-8"))
    keys = [e["key"] for e in j["entries"] if e["key"].startswith("FIELD_")]
    assert keys == ["FIELD_2026-11-05", "FIELD_2026-11-19", "FIELD_2026-12-03"]
    assert j["last_field_cut"] == "2026-12-03"


def test_fixed_rule_is_never_used_in_entries_and_drifts_from_hours(demo_out):
    wb = load_workbook(demo_out / "2026-11" / "journal_entries_112026.xlsx", read_only=True)
    for ws in wb.worksheets:
        if ws.title != "FIXED_VS_HOURS":
            assert all("MIX01" not in str(c) for row in ws.iter_rows(values_only=True) for c in row)
    f = json.loads((demo_out / "2026-11" / "fixed_vs_hours_112026.json").read_text(encoding="utf-8"))
    assert max(Decimal(c["max_abs_difference_points"]) for c in f["comparison"]) > 10
