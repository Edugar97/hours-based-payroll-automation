"""Property-based tests: allocations always add up, rounding lands where it should, entries balance."""

import datetime as dt
from decimal import Decimal
from fractions import Fraction

from hypothesis import given, settings
from hypothesis import strategies as st

from payroll_automation.config import Month
from payroll_automation.ingest.registers import Register, RegisterRow
from payroll_automation.journal.entries import admin_entries, hours_split_entry
from payroll_automation.money import allocate

AREAS = ["LAB", "GRH", "NUR", "SAL", "ADM"]
cents = st.integers(min_value=0, max_value=5_000_000).map(lambda c: Decimal(c) / 100)
weights = st.dictionaries(st.sampled_from(AREAS), st.integers(min_value=1, max_value=10_000).map(Fraction),
                          min_size=1, max_size=5)


@given(total=cents, w=weights)
def test_allocation_adds_up_exactly(total, w):
    shares = allocate(total, w)
    assert sum(shares.values()) == total


@given(total=cents, w=weights)
def test_rounding_difference_is_small_and_goes_to_the_largest_base(total, w):
    shares = allocate(total, w)
    wsum = sum(w.values())
    exact = {a: Fraction(str(total)) * v / wsum for a, v in w.items()}
    largest = max(w, key=lambda a: w[a])
    for a in w:
        gap = abs(Fraction(str(shares[a])) - exact[a])
        if a == largest:
            assert gap < 1
        else:
            assert gap <= Fraction(1, 200)


money = st.integers(min_value=0, max_value=200_000).map(lambda c: Decimal(c) / 100)
hours = st.one_of(st.none(), st.integers(min_value=0, max_value=20_000).map(lambda c: Decimal(c) / 100))


@st.composite
def register_rows(draw):
    rows = []
    for i in range(draw(st.integers(min_value=1, max_value=12))):
        net, tax, adv, pdiem = draw(money), draw(money), draw(money), draw(money)
        rows.append(RegisterRow(f"99{i:04d}", f"P{i}", {"net_pay": net, "income_tax": tax, "advances": adv,
                                                         "per_diem": min(pdiem, net + adv)},
                                {"LAB": draw(hours), "GRH": draw(hours), "NUR": draw(hours)}))
    # at least one row with hours, so the register-level fallback exists
    rows[0].hours["GRH"] = Decimal("1.00")
    return rows


@settings(max_examples=60, deadline=None)
@given(rows=register_rows())
def test_hours_split_entries_always_balance(rows):
    reg = Register(None, "FIELD", dt.date(2026, 11, 6), dt.date(2026, 11, 19), dt.datetime(2026, 11, 20), rows)
    e = hours_split_entry(reg, "FIELD", dt.date(2026, 11, 19), "FIELD CREW PAYROLL TO 2026-11-19")
    assert e.balanced
    assert e.matches_source


@st.composite
def admin_rows(draw):
    rows = []
    for i in range(draw(st.integers(min_value=1, max_value=8))):
        cols = {a: draw(money) for a in AREAS}
        if not any(cols.values()):
            cols["ADM"] = Decimal("500.00")
        commission = draw(money) if cols["SAL"] else Decimal("0")
        net = sum(cols.values()) + commission
        rows.append(RegisterRow(f"99{i:04d}", f"P{i}", {**cols, "commission": commission, "net_pay": net,
                                                         "income_tax": draw(money), "advances": Decimal("0"),
                                                         "per_diem": Decimal("0")}))
    return rows


@settings(max_examples=60, deadline=None)
@given(rows=admin_rows())
def test_admin_entries_always_balance(rows):
    reg = Register(None, "ADMIN", dt.date(2026, 11, 1), dt.date(2026, 11, 30), dt.datetime(2026, 12, 1), rows)
    for e in admin_entries(reg, Month(2026, 11)):
        assert e.balanced
        assert e.matches_source
