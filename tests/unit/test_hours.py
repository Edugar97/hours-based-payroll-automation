import datetime as dt
from decimal import Decimal
from fractions import Fraction

import pandas as pd

from payroll_automation.config import DEFAULT_DATA, Context, Month, Params, catorcena_cuts, catorcena_period
from payroll_automation.erp.activities import summarize
from payroll_automation.hours import field_premiums, probable_terminations, register_weights
from payroll_automation.ingest.discovery import discover
from payroll_automation.ingest.registers import Register, RegisterRow

NOV = Month(2026, 11)


def log(rows):
    df = pd.DataFrame(rows, columns=["date", "employee_id", "operator", "activity", "area", "minutes"])
    df["date"] = pd.to_datetime(df["date"]).dt.date
    return df


def test_catorcena_calendar_from_anchor():
    cuts = catorcena_cuts(dt.date(2026, 9, 24), dt.date(2026, 10, 1), dt.date(2026, 12, 31))
    assert cuts[:4] == [dt.date(2026, 10, 8), dt.date(2026, 10, 22), dt.date(2026, 11, 5), dt.date(2026, 11, 19)]
    assert catorcena_period(dt.date(2026, 12, 3)) == (dt.date(2026, 11, 20), dt.date(2026, 12, 3))


def test_calendar_month_cut_for_period_crossing_month_end():
    # period 20/11 - 03/12: only the November minutes count for November
    df = log([("2026-11-27", "1", "x", "TRANSPLANT", "GRH", 487), ("2026-11-30", "1", "x", "IRRIGATION", "NUR", 501),
              ("2026-12-01", "1", "x", "IRRIGATION", "NUR", 499), ("2026-11-28", "1", "x", "ABSENTEEISM", "", 480)])
    s = summarize(df, NOV.first, NOV.last)
    assert s.total("1") == 487 + 501
    assert s.by_area["1"] == {"GRH": 487, "NUR": 501}
    assert s.absent_minutes["1"] == 480
    assert s.last_activity["1"] == dt.date(2026, 11, 30)


def test_premiums_only_from_periods_paid_in_the_month():
    ctx = Context(NOV, Params.load(), data_dir=DEFAULT_DATA, as_of=dt.date(2026, 12, 10))
    disc = discover(ctx)
    assert [r.cut for r in disc.field_spu] == [dt.date(2026, 11, 5), dt.date(2026, 11, 19)]
    assert dt.date(2026, 12, 3) in [r.cut for r in disc.field_journal]
    all_regs = disc.field_spu + [r for r in disc.field_journal if r.cut not in {x.cut for x in disc.field_spu}]
    emp = "990031"
    assert field_premiums(disc.field_spu, emp) <= field_premiums(all_regs, emp)


def test_probable_termination_needs_low_minutes_and_early_last_activity():
    rows = []
    for d in pd.date_range("2026-11-02", "2026-11-30"):
        for e in ("a", "b", "c"):
            rows.append((d.date(), e, e, "WEEDING", "NUR", 500))
        if d.day <= 10:
            rows.append((d.date(), "gone", "gone", "WEEDING", "NUR", 500))
    for d in pd.date_range("2026-11-20", "2026-11-30"):  # low minutes but still working at month end
        rows.append((d.date(), "late", "late", "WEEDING", "NUR", 500))
    s = summarize(log(rows), NOV.first, NOV.last)
    flags = probable_terminations(s, ["a", "b", "c", "gone", "late"], NOV, 0.5)
    assert [f.employee_id for f in flags] == ["gone"]
    assert flags[0].last_activity == dt.date(2026, 11, 10)


def test_rows_without_hours_use_the_register_hours():
    def row(emp, lab, grh, nur):
        return RegisterRow(emp, emp, {"net_pay": Decimal("100")},
                           {"LAB": lab and Decimal(lab), "GRH": grh and Decimal(grh), "NUR": nur and Decimal(nur)})
    reg = Register(None, "GNO", NOV.first, NOV.last, dt.datetime(2026, 12, 1), [row("a", "10", "30", None),
                                                                               row("b", None, None, None)])
    per_row, total, warnings = register_weights(reg)
    assert per_row["a"] == {"LAB": Fraction(10), "GRH": Fraction(30)}
    assert per_row["b"] == total
    assert len(warnings) == 1 and "b" in warnings[0]
