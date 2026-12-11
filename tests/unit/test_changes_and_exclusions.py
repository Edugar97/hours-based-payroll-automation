import datetime as dt
import json

from payroll_automation.filing.changes import Proposal, apply_answers, lookup_uploaded_csv
from payroll_automation.filing.spu_csv import read_csv


def test_answers_confirm_and_leave_the_rest_pending():
    proposals = [Proposal("HIRE", "1", "A", "", {"hire_date": "2026-11-16"}),
                 Proposal("HIRE", "2", "B", "", {"hire_date": "2026-11-02"}),
                 Proposal("TERMINATION", "3", "C", "", {"date": "2026-11-12"}),
                 Proposal("TERMINATION", "4", "D", "", {"date": "2026-11-20"}),
                 Proposal("SUBSIDY", "5", "E", "")]
    answers = {"hires": [{"employee_id": "1", "isss_number": "991234567", "institution": "MAX"},
                         {"employee_id": "2", "isss_number": "12345", "institution": "MAX"}],
               "terminations": [{"employee_id": "3", "confirmed": True, "date": "2026-11-12"}]}
    c = apply_answers(proposals, answers)
    assert c.hires["1"]["isss_number"] == "991234567"
    assert c.hires["2"]["isss_number"] == "000000000"  # malformed -> never passed through
    assert c.terminations == {"3": dt.date(2026, 11, 12)}
    assert c.subsidies == {"5": "continues"}
    assert len(c.pending) == 3


def test_affiliation_found_in_last_months_uploaded_csv(tmp_path):
    p = tmp_path / "102026.csv"
    p.write_text("99999999999999,999999999,102026,001,991111111,01,998887776,MAX,A,,B,C,,408.80,0.00,0.00,31,8,0,01,00\r\n",
                 encoding="utf-8")
    assert lookup_uploaded_csv(p, "991111111") == {"isss_number": "998887776", "institution": "MAX"}
    assert lookup_uploaded_csv(p, "990000000") is None


def test_uninsured_field_crew_and_transport_are_not_declared(demo_out):
    summary = json.loads((demo_out / "2026-11" / "filing_summary_112026.json").read_text(encoding="utf-8"))
    excluded = {x["employee_id"] for x in summary["excluded"]}
    assert excluded == {"", "990051", "990052", "990053"}
    declared = {ln["employee_id"] for ln in summary["lines_detail"]}
    assert not declared & {"990051", "990052", "990053"}
    assert len(read_csv(demo_out / "2026-11" / "112026.csv")) == 50
