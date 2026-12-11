import datetime as dt
from decimal import Decimal

import pytest

from payroll_automation.config import Month, Params
from payroll_automation.filing.rules import Employee, MonthInput, compute_line, days_for_amount, hours_amount

NOV = Month(2026, 11)
PARAMS = Params.load()
D = Decimal


def emp(method="PAYROLL", base="425.00", group="LAB", isss="991234567", inst="COF"):
    return Employee("990999", "991111111", isss, inst, "ANA", "", "PÉREZ", "LÓPEZ", "", group, method, D(base))


def test_amount_above_base_is_code_02_with_additional_pay():
    ln = compute_line(emp(), MonthInput(amount=D("460.50")), NOV, PARAMS)
    assert (ln.salary, ln.additional, ln.days, ln.code1, ln.code2) == (D("425.00"), D("35.50"), 30, "02", "00")


def test_amount_equal_to_base_is_code_01():
    ln = compute_line(emp(), MonthInput(amount=D("425.00")), NOV, PARAMS)
    assert (ln.salary, ln.additional, ln.code1) == (D("425.00"), D("0.00"), "01")


def test_amount_below_base_is_code_05_with_days_formula():
    ln = compute_line(emp(), MonthInput(amount=D("382.50")), NOV, PARAMS)
    # INT(382.50 / (408.80 / 30)) - 1 = INT(28.07) - 1 = 27
    assert (ln.salary, ln.additional, ln.days, ln.code1) == (D("382.50"), D("0.00"), 27, "05")


def test_days_never_below_one():
    assert days_for_amount(D("5.00"), D("408.80"), 30) == 1


def test_termination_is_code_07():
    ln = compute_line(emp("HOURS", "408.80", "FIELD"), MonthInput(amount=D("181.27"), termination_date=dt.date(2026, 11, 12)),
                      NOV, PARAMS)
    assert (ln.code1, ln.code2, ln.days) == ("05", "07", 12)


def test_hire_is_code_08():
    ln = compute_line(emp(), MonthInput(amount=D("500.00"), hire_date=dt.date(2026, 11, 1)), NOV, PARAMS)
    assert ln.code2 == "08"


def test_admin_mid_month_hire_days_and_code_05():
    ln = compute_line(emp("ADMIN", "600.00", "ADMIN"),
                      MonthInput(admin_salary=D("300.00"), hire_date=dt.date(2026, 11, 16)), NOV, PARAMS)
    assert (ln.salary, ln.days, ln.code1, ln.code2) == (D("300.00"), 15, "05", "08")


def test_admin_with_bonus_is_code_02():
    ln = compute_line(emp("ADMIN", "700.00", "ADMIN"), MonthInput(admin_salary=D("700.00"), admin_additional=D("95.10")),
                      NOV, PARAMS)
    assert (ln.salary, ln.additional, ln.code1, ln.days) == (D("700.00"), D("95.10"), "02", 30)


def test_subsidy_is_35_with_codes_12_00_full_month():
    ln = compute_line(emp("SUBSIDY"), MonthInput(), NOV, PARAMS)
    assert (ln.salary, ln.additional, ln.days, ln.code1, ln.code2) == (D("35.00"), D("0.00"), 30, "12", "00")


@pytest.mark.parametrize("isss, inst", [("000000000", "COF"), ("", "COF"), ("991234567", "")])
def test_missing_affiliation_blocks(isss, inst):
    assert compute_line(emp(isss=isss, inst=inst), MonthInput(amount=D("425.00")), NOV, PARAMS).status == "BLOCKED"


def test_hours_amount_rounds_once_then_adds_premiums():
    assert hours_amount(50, D("2.13"), D("10.00")) == D("11.78")
