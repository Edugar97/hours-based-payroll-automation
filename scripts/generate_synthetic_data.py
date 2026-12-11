"""Generate the synthetic monthly "inboxes" used by the demo, the tests and the notebook.

    python scripts/generate_synthetic_data.py --seed 42 [--out data/synthetic]

Everything is fictitious and reproducible: names (Faker es_MX), document numbers, amounts and
minute-exact activity logs. Every synthetic identifier starts with 99. With the same seed the
CSV, JSON and PDF files are byte-identical and the .xlsx files have identical cell contents.

Layout produced::

    shared/                      contracts.xlsx, legacy_percentages.xlsx
    2026-09/                     book_092026.xlsx (base book), journal_summary_092026.json
    2026-10/inbox/ ...           registers, ERP extract, legacy activity export
    2026-10/demo_answers_102026.json
    2026-11/inbox/ ...           + the deliberate scenarios (see docs/data-dictionary.md)
    2026-11/demo_answers_112026.json
    2026-12/inbox/               field-crew register to 2026-12-03, ERP extract 1-3 Dec
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import random
import shutil
import sys
from dataclasses import dataclass, field
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

from faker import Faker
from openpyxl import Workbook
from reportlab import rl_config
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from payroll_automation.config import Month, Params, catorcena_cuts, catorcena_period  # noqa: E402
from payroll_automation.filing.rules import Employee  # noqa: E402
from payroll_automation.filing.workbook import write_book  # noqa: E402
from payroll_automation.money import ZERO, pay_for_minutes, round_money  # noqa: E402

rl_config.invariant = 1

START = dt.date(2026, 9, 25)
END = dt.date(2026, 12, 3)
FIXED_TS = dt.datetime(2026, 12, 10, 8, 0, 0)

REGISTER_COLUMNS = [
    "employee_id", "name", "hours_lab", "hours_grh", "hours_nur", "regular_pay", "overtime_pay",
    "night_premium", "bonus", "vacation_premium", "per_diem", "total", "isss_withheld",
    "afp_withheld", "income_tax", "advances", "net_pay",
]
EXCEL_COLUMNS = [
    "employee_id", "name", "cost_center_legacy", "LAB", "GRH", "NUR", "SAL", "ADM", "bonus",
    "commission", "total", "isss_withheld", "afp_withheld", "income_tax", "advances", "net_pay",
]
ACTIVITIES = {
    "LAB": [("SUBCULTURE", "Subculture of explants"), ("ROOTING", "Rooting stage transfer"),
            ("MEDIA_PREP", "Culture media preparation"), ("INITIATION", "In-vitro initiation")],
    "GRH": [("TRANSPLANT", "Transplant to trays"), ("ACCLIMATIZATION", "Acclimatization tunnel"),
            ("HARDENING", "Hardening and selection")],
    "NUR": [("IRRIGATION", "Irrigation and fertigation"), ("PACKING", "Packing for dispatch"),
            ("POTTING", "Potting into bags"), ("WEEDING", "Weeding and cleaning")],
}
PRODUCTS = ["Banana Grand Naine plantlet", "Pineapple MD2 plantlet", "Orchid Phalaenopsis plantlet",
            "Strawberry Albion plantlet", "Sugarcane CP72 plantlet", "Plantain Curare plantlet"]
# Crew-level LAB/GRH/NUR mix of each 14-day period (by cut-off date): it drifts away from the
# fixed 10/30/60 rule, which is what the hours-based allocation is meant to show.
FIELD_MIX = {
    dt.date(2026, 10, 8): (0.12, 0.40, 0.48),
    dt.date(2026, 10, 22): (0.18, 0.47, 0.35),
    dt.date(2026, 11, 5): (0.08, 0.36, 0.56),
    dt.date(2026, 11, 19): (0.22, 0.45, 0.33),
    dt.date(2026, 12, 3): (0.10, 0.28, 0.62),
}


@dataclass
class Person:
    employee_id: str
    dui: str
    isss_number: str
    institution: str
    first_name: str
    second_name: str
    first_surname: str
    second_surname: str
    married_surname: str
    group: str  # LAB, GNO, FIELD, FIELD_NOISSS, ADMIN, SECURITY
    base_salary: Decimal
    hire_date: dt.date
    mix: tuple[float, float, float] = (1.0, 0.0, 0.0)
    columns: dict[str, Decimal] = field(default_factory=dict)
    cost_center_legacy: str = ""
    last_day: dt.date | None = None
    subsidy: bool = False
    title: str = ""

    @property
    def full_name(self) -> str:
        parts = [self.first_name, self.second_name, self.first_surname, self.second_surname]
        name = " ".join(p for p in parts if p)
        return f"{name} de {self.married_surname}" if self.married_surname else name


D = Decimal


def money(x) -> Decimal:
    return round_money(Fraction(str(x)) if not isinstance(x, Fraction) else x)


def income_tax(taxable: Decimal) -> Decimal:
    """Simplified, fictitious withholding table (not the official one)."""
    if taxable <= D("550.00"):
        return ZERO
    if taxable <= D("895.24"):
        return money((taxable - D("550.00")) * D("0.10") + D("17.67"))
    return money((taxable - D("895.24")) * D("0.20") + D("60.00"))


def deductions(gross: Decimal, per_diem: Decimal, insured: bool, params: Params) -> tuple:
    taxable_base = gross - per_diem
    if not insured:
        return ZERO, ZERO, ZERO
    isss = money(min(taxable_base, D("1000.00")) * params.rate("isss", "employee_rate"))
    afp = money(taxable_base * params.rate("afp", "employee_rate"))
    tax = income_tax(taxable_base - isss - afp)
    return isss, afp, tax


class Generator:
    def __init__(self, seed: int, out: Path):
        self.seed = seed
        self.rng = random.Random(seed)
        self.fake = Faker("es_MX")
        self.fake.seed_instance(seed)
        self.out = out
        self.params = Params.load()
        self.rate = self.params.hourly_rate
        self.used_numbers: set[str] = set()
        self.people: list[Person] = []
        self.log: list[dict] = []

    # ------------------------------------------------------------------ people
    def number(self) -> str:
        while True:
            n = "99" + f"{self.rng.randrange(0, 10**7):07d}"
            if n not in self.used_numbers:
                self.used_numbers.add(n)
                return n

    def person(self, seq: int, group: str, base, female: bool | None = None, **kw) -> Person:
        female = self.rng.random() < 0.5 if female is None else female
        first = self.fake.first_name_female() if female else self.fake.first_name_male()
        second = self.fake.first_name_female() if female else self.fake.first_name_male()
        if second == first:
            second = ""
        p = Person(
            employee_id=f"99{seq:04d}",
            dui=self.number(),
            isss_number=self.number(),
            institution=self.rng.choice(["COF", "MAX"]),
            first_name=first,
            second_name=second,
            first_surname=self.fake.last_name(),
            second_surname=self.fake.last_name(),
            married_surname="",
            group=group,
            base_salary=D(str(base)).quantize(D("0.01")),
            hire_date=dt.date(self.rng.randint(2015, 2025), self.rng.randint(1, 12), self.rng.randint(1, 28)),
            **kw,
        )
        return p

    def build_people(self):
        rng = self.rng
        for i in range(1, 21):
            base = rng.choice(["408.80", "408.80", "425.00", "440.00", "460.00"])
            mix = (1.0, 0.0, 0.0) if i % 7 else (0.85, 0.0, 0.15)
            p = self.person(i, "LAB", base, mix=mix)
            if i == 20:  # scenario 9: maternity subsidy that continues
                p = self.person(i, "LAB", "425.00", female=True, mix=mix, subsidy=True)
                p.married_surname = self.fake.last_name()
            self.people.append(p)
        for i in range(21, 29):
            lab = rng.uniform(0.04, 0.15)
            grh = rng.uniform(0.35, 0.60)
            base = rng.choice(["420.00", "450.00", "480.00", "520.00"])
            self.people.append(self.person(i, "GNO", base, mix=(lab, grh, 1 - lab - grh)))
        for i in range(31, 44):
            p = self.person(i, "FIELD", self.params.min_wage)
            if i == 43:
                p.last_day = dt.date(2026, 10, 9)  # scenario 11: termination confirmed in October
            if i == 38:
                p.last_day = dt.date(2026, 11, 12)  # scenario 8: stops coming on 12 Nov
            self.people.append(p)
        for i in range(51, 54):
            p = self.person(i, "FIELD_NOISSS", self.params.min_wage)
            p.isss_number = ""
            p.institution = ""
            self.people.append(p)
        admin = [
            (61, "980.00", {"ADM": 1}, "ADM", "Accountant"),
            (62, "1450.00", {"LAB": 0.4, "GRH": 0.3, "NUR": 0.3}, "LAB", "Production manager"),
            (63, "720.00", {"NUR": 1}, "ADM", "Nursery supervisor"),  # scenario 5
            (64, "650.00", {"ADM": 1}, "ADM", "HR assistant"),
            (65, "900.00", {"LAB": 1}, "LAB", "Laboratory supervisor"),
            (66, "700.00", {"SAL": 1}, "SAL", "Sales representative"),
            (67, "700.00", {"SAL": 1}, "SAL", "Sales representative"),
            (68, "600.00", {"ADM": 1}, "ADM", "Administrative assistant"),  # scenario 3: hired 16 Nov
        ]
        for seq, base, shares, cc, title in admin:
            p = self.person(seq, "ADMIN", base, title=title, cost_center_legacy=cc)
            p.columns = split_columns(p.base_salary, shares)
            if seq == 68:
                p.hire_date = dt.date(2026, 11, 16)
                p.isss_number = ""
                p.institution = ""
            self.people.append(p)
        for seq, base in ((71, "408.80"), (72, "430.00")):
            p = self.person(seq, "SECURITY", base, cost_center_legacy="NUR", title="Security guard")
            p.columns = {"NUR": p.base_salary}
            self.people.append(p)

    def by_id(self, employee_id: str) -> Person:
        return next(p for p in self.people if p.employee_id == employee_id)

    # ------------------------------------------------------------ activity log
    def cut_for(self, day: dt.date) -> dt.date:
        for cut in sorted(FIELD_MIX):
            start, end = catorcena_period(cut)
            if start <= day <= end:
                return cut
        raise ValueError(day)

    def person_mix(self, p: Person, day: dt.date) -> tuple[float, float, float]:
        if p.group not in ("FIELD", "FIELD_NOISSS"):
            return p.mix
        cut = self.cut_for(day)
        key = (p.employee_id, cut)
        if key not in self._field_mix:
            base = FIELD_MIX[cut]
            noisy = [max(0.01, b + self.rng.uniform(-0.08, 0.08)) for b in base]
            s = sum(noisy)
            self._field_mix[key] = tuple(n / s for n in noisy)
        return self._field_mix[key]

    def build_log(self):
        self._field_mix: dict = {}
        unpaid = {dt.date(2026, 11, 9), dt.date(2026, 11, 10), dt.date(2026, 11, 11)}  # scenario 10
        workers = [p for p in self.people if p.group in ("LAB", "GNO", "FIELD", "FIELD_NOISSS") and not p.subsidy]
        day = START
        po_seq = 0
        while day <= END:
            if day.weekday() == 6:
                day += dt.timedelta(days=1)
                continue
            for p in workers:
                if p.last_day and day > p.last_day:
                    continue
                name = p.full_name
                absent = self.rng.random() < 0.025 or (p.employee_id == "990007" and day in unpaid)
                if absent:
                    self.log.append(self.row(day, p, name, "", "ABSENTEEISM", "Absence (no activity)", "", 480, 0))
                    continue
                field = p.group.startswith("FIELD")
                if day.weekday() == 5:
                    total = self.rng.randint(290, 365) if field else self.rng.randint(230, 300)
                else:
                    total = self.rng.randint(495, 548) if field else self.rng.randint(455, 505)
                n_rows = self.rng.choice([1, 2, 2, 3])
                cuts = sorted(self.rng.sample(range(25, total - 25), n_rows - 1)) if n_rows > 1 else []
                bounds = [0, *cuts, total]
                mix = self.person_mix(p, day)
                for a, b in zip(bounds, bounds[1:], strict=False):
                    area = self.rng.choices(["LAB", "GRH", "NUR"], weights=mix)[0]
                    activity, desc = self.rng.choice(ACTIVITIES[area])
                    po_seq += 1
                    self.log.append(self.row(day, p, name, area, activity, desc, po_seq, b - a))
            day += dt.timedelta(days=1)

    def row(self, day, p, name, area, activity, desc, po_seq, minutes, _=None) -> dict:
        if activity == "ABSENTEEISM":
            return {"date": day.isoformat(), "employee_id": p.employee_id, "operator": name,
                    "production_order": "", "product": "", "description": desc, "batch": "",
                    "activity": activity, "area": "", "initial_qty": 0, "final_qty": 0, "minutes": minutes}
        product = PRODUCTS[po_seq % len(PRODUCTS)]
        initial = self.rng.randint(150, 1800)
        final = initial - self.rng.randint(0, max(1, initial // 25))
        return {"date": day.isoformat(), "employee_id": p.employee_id, "operator": name,
                "production_order": f"99{4000 + (po_seq % 600):04d}", "product": product,
                "description": desc, "batch": f"L26-{(po_seq * 7) % 9000 + 1000}",
                "activity": activity, "area": area, "initial_qty": initial, "final_qty": final,
                "minutes": minutes}

    def minutes(self, employee_id: str, start: dt.date, end: dt.date) -> dict[str, int]:
        out = {"LAB": 0, "GRH": 0, "NUR": 0}
        for r in self.log:
            if r["employee_id"] == employee_id and r["area"] and start.isoformat() <= r["date"] <= end.isoformat():
                out[r["area"]] += r["minutes"]
        return out

    # --------------------------------------------------------------- registers
    def monthly_register(self, month: Month, group: str) -> list[dict]:
        rows = []
        for p in self.people:
            if p.group != group or p.subsidy:
                continue
            mins = self.minutes(p.employee_id, month.first, month.last)
            regular = p.base_salary
            extras = self.rng.random()
            overtime = money(self.rng.uniform(8, 45)) if extras < 0.35 else ZERO
            night = D("12.50") if group == "GNO" and self.rng.random() < 0.3 else ZERO
            bonus = self.rng.choice([ZERO, ZERO, D("15.00"), D("25.00")])
            vacation = money(p.base_salary / 2 * D("0.30")) if self.rng.random() < 0.08 else ZERO
            per_diem = self.rng.choice([ZERO, ZERO, ZERO, D("12.00"), D("18.00")])
            advances = self.rng.choice([ZERO, ZERO, ZERO, D("25.00"), D("40.00")])
            if p.employee_id == "990007" and month == Month(2026, 11):  # scenario 10: 3 unpaid days
                regular = p.base_salary - money(p.base_salary / 30 * 3)
                overtime = night = bonus = vacation = per_diem = ZERO
            hours = {a: money(Fraction(m, 60)) for a, m in mins.items()}
            if p.employee_id == "990025" and month == Month(2026, 11):  # scenario 12: no printed hours
                hours = {a: None for a in hours}
            rows.append(self.money_row(p, hours, regular, overtime, night, bonus, vacation, per_diem, advances, True))
        return rows

    def money_row(self, p, hours, regular, overtime, night, bonus, vacation, per_diem, advances, insured):
        total = regular + overtime + night + bonus + vacation + per_diem
        isss, afp, tax = deductions(total, per_diem, insured, self.params)
        net = total - isss - afp - tax - advances
        return {"employee_id": p.employee_id, "name": p.full_name,
                "hours_lab": hours["LAB"], "hours_grh": hours["GRH"], "hours_nur": hours["NUR"],
                "regular_pay": regular, "overtime_pay": overtime, "night_premium": night, "bonus": bonus,
                "vacation_premium": vacation, "per_diem": per_diem, "total": total, "isss_withheld": isss,
                "afp_withheld": afp, "income_tax": tax, "advances": advances, "net_pay": net}

    def field_register(self, cut: dt.date, variant: str = "final") -> list[dict]:
        start, end = catorcena_period(cut)
        rows = []
        state = random.Random(f"{self.seed}-{cut}")  # the same draws for both versions of a register
        for p in self.people:
            if not p.group.startswith("FIELD"):
                continue
            if p.last_day and p.last_day < start:
                continue
            mins = self.minutes(p.employee_id, start, end)
            total_min = sum(mins.values())
            regular = pay_for_minutes(total_min, self.rate)
            night = state.choice([ZERO, ZERO, ZERO, D("6.40"), D("9.60")])
            bonus = state.choice([ZERO, ZERO, D("10.00"), D("15.00")])
            vacation = D("61.32") if state.random() < 0.07 else ZERO
            advances = state.choice([ZERO, ZERO, D("20.00")])
            if variant == "old" and p.employee_id == "990034":  # scenario 2: wrong bonus in the old version
                bonus = D("150.00")
            hours = {a: money(Fraction(m, 60)) for a, m in mins.items()}
            rows.append(self.money_row(p, hours, regular, ZERO, night, bonus, vacation, ZERO, advances,
                                       p.group == "FIELD"))
        transport = D("45.00")
        rows.append({"employee_id": "", "name": "TRANSPORT", "hours_lab": None, "hours_grh": None,
                     "hours_nur": None, "regular_pay": ZERO, "overtime_pay": ZERO, "night_premium": ZERO,
                     "bonus": ZERO, "vacation_premium": ZERO, "per_diem": ZERO, "total": transport,
                     "isss_withheld": ZERO, "afp_withheld": ZERO, "income_tax": ZERO, "advances": ZERO,
                     "net_pay": transport})
        return rows

    def excel_register(self, month: Month, group: str) -> list[dict]:
        rows = []
        for p in self.people:
            if p.group != group:
                continue
            if p.hire_date > month.last:
                continue
            columns = dict(p.columns)
            if p.hire_date >= month.first:  # prorated first month (days from hire / 30)
                days = (month.last - p.hire_date).days + 1
                columns = split_columns(money(p.base_salary * days / 30), {k: 1 for k in columns})
            bonus = self.rng.choice([ZERO, ZERO, D("50.00")]) if group == "ADMIN" else self.rng.choice([ZERO, D("20.00")])
            commission = money(self.rng.uniform(60, 180)) if "SAL" in p.columns else ZERO
            advances = self.rng.choice([ZERO, ZERO, D("50.00")])
            total = sum(columns.values(), ZERO) + bonus + commission
            isss, afp, tax = deductions(total, ZERO, True, self.params)
            net = total - isss - afp - tax - advances
            rows.append({"employee_id": p.employee_id, "name": p.full_name,
                         "cost_center_legacy": p.cost_center_legacy,
                         **{a: columns.get(a, ZERO) for a in ("LAB", "GRH", "NUR", "SAL", "ADM")},
                         "bonus": bonus, "commission": commission, "total": total, "isss_withheld": isss,
                         "afp_withheld": afp, "income_tax": tax, "advances": advances, "net_pay": net})
        return rows

    # ---------------------------------------------------------------- writers
    def write_pdf(self, path: Path, kind: str, start: dt.date, end: dt.date, generated: dt.datetime, rows,
                  total_delta: Decimal = ZERO):
        """Write a register PDF. ``total_delta`` alters the printed TOTAL (only used by the tests)."""
        path.parent.mkdir(parents=True, exist_ok=True)
        doc = SimpleDocTemplate(str(path), pagesize=landscape(A4), leftMargin=8 * mm, rightMargin=8 * mm,
                                topMargin=10 * mm, bottomMargin=10 * mm, title=f"Payroll register {kind}",
                                author="AgroDemo HR (fictitious)", creator="synthetic-data-generator",
                                subject="Synthetic payroll register")
        h = ParagraphStyle("h", fontName="Helvetica-Bold", fontSize=11, leading=14)
        t = ParagraphStyle("t", fontName="Helvetica", fontSize=8.5, leading=11)
        story = [Paragraph(self.params.company_name, h),
                 Paragraph(f"Payroll register: {kind}", t),
                 Paragraph(f"Period: {start.isoformat()} to {end.isoformat()}", t),
                 Paragraph(f"Generated: {generated:%Y-%m-%d %H:%M}", t), Spacer(1, 4 * mm)]
        hs = ParagraphStyle("hs", fontName="Helvetica-Bold", fontSize=5.5, leading=6.5)
        data = [[Paragraph(c.replace("_", " "), hs) for c in REGISTER_COLUMNS]]
        totals = {c: ZERO for c in REGISTER_COLUMNS[2:]}
        for r in rows:
            line = []
            for c in REGISTER_COLUMNS:
                v = r[c]
                if c in totals and v is not None:
                    totals[c] += v
                line.append("" if v is None else (f"{v:.2f}" if isinstance(v, Decimal) else str(v)))
            data.append(line)
        totals["total"] += total_delta
        data.append(["TOTAL", ""] + [f"{totals[c]:.2f}" for c in REGISTER_COLUMNS[2:]])
        widths = [15 * mm, 52 * mm] + [13.2 * mm] * 15
        table = Table(data, colWidths=widths, repeatRows=1)
        table.setStyle(TableStyle([
            ("FONT", (0, 0), (-1, -1), "Helvetica", 6),
            ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 5.5),
            ("FONT", (0, -1), (-1, -1), "Helvetica-Bold", 6),
            ("GRID", (0, 0), (-1, -1), 0.3, colors.grey),
            ("ALIGN", (2, 1), (-1, -1), "RIGHT"),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E8E8E8")),
        ]))
        story.append(table)
        doc.build(story)

    def write_excel(self, path: Path, kind: str, month: Month, generated: dt.datetime, rows, total_last_row=None):
        path.parent.mkdir(parents=True, exist_ok=True)
        wb = Workbook()
        ws = wb.active
        ws.title = "Register"
        ws["A1"] = self.params.company_name
        ws["A2"] = f"Payroll register: {kind}"
        ws["A3"] = f"Period: {month.first.isoformat()} to {month.last.isoformat()}"
        ws["A4"] = f"Generated: {generated:%Y-%m-%d %H:%M}"
        for j, c in enumerate(EXCEL_COLUMNS, start=1):
            ws.cell(row=6, column=j, value=c)
        first = 7
        for i, r in enumerate(rows):
            for j, c in enumerate(EXCEL_COLUMNS, start=1):
                v = r[c]
                ws.cell(row=first + i, column=j, value=float(v) if isinstance(v, Decimal) else v)
        last = first + len(rows) - 1
        total_row = last + 1
        ws.cell(row=total_row, column=1, value="TOTAL")
        sum_last = total_last_row or last  # scenario 4: a fixed range that leaves out new rows
        for j in range(4, len(EXCEL_COLUMNS) + 1):
            col = ws.cell(row=6, column=j).column_letter
            ws.cell(row=total_row, column=j, value=f"=SUM({col}{first}:{col}{sum_last})")
        set_props(wb)
        wb.save(path)

    def write_table(self, path: Path, header: list[str], rows: list[list], sheet: str):
        path.parent.mkdir(parents=True, exist_ok=True)
        wb = Workbook()
        ws = wb.active
        ws.title = sheet
        ws.append(header)
        for r in rows:
            ws.append([float(v) if isinstance(v, Decimal) else v for v in r])
        set_props(wb)
        wb.save(path)

    def write_json(self, path: Path, obj):
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(obj, fh, ensure_ascii=False, indent=1, sort_keys=False, default=str)
            fh.write("\n")

    def erp_extract(self, path: Path, start: dt.date, end: dt.date):
        rows = [r for r in self.log if start.isoformat() <= r["date"] <= end.isoformat()]
        self.write_json(path, {"tool": "operator_hours_report",
                               "params": {"date_from": start.isoformat(), "date_to": end.isoformat(),
                                          "group_by": "detail"},
                               "rows": rows})
        return rows

    def legacy_export(self, path: Path, rows: list[dict], stale: bool):
        rows = [dict(r) for r in rows]
        if stale:  # scenario 1: rows corrected in the ERP after this export was taken
            candidates = [i for i, r in enumerate(rows) if r["area"]]
            for i in sorted(random.Random(self.seed + 1).sample(candidates, 4)):
                rows[i]["minutes"] = rows[i]["minutes"] + random.Random(i).choice([-45, -30, 35, 60])
        header = list(rows[0].keys())
        self.write_table(path, header, [[r[c] for c in header] for r in rows], "export")

    # ------------------------------------------------------------------- run
    def run(self):
        if self.out.exists():
            shutil.rmtree(self.out)
        self.build_people()
        self.build_log()
        oct_, nov, dec = Month(2026, 10), Month(2026, 11), Month(2026, 12)

        # shared: contracts and legacy split percentages
        contracts = [[p.employee_id, p.dui, p.first_name, p.second_name, p.first_surname, p.second_surname,
                      p.married_surname, p.group, p.base_salary, p.hire_date.isoformat()]
                     for p in self.people if p.group != "FIELD_NOISSS"]
        self.write_table(self.out / "shared" / "contracts.xlsx",
                         ["employee_id", "dui", "first_name", "second_name", "first_surname", "second_surname",
                          "married_surname", "group", "base_salary", "hire_date"], contracts, "contracts")
        legacy = [["990020", self.by_id("990020").full_name, 100, 0, 0, 0, 0,
                   "Maternity leave: no activity minutes; split kept from her last month of work"]]
        for p in self.people:
            if p.group == "SECURITY":
                legacy.append([p.employee_id, p.full_name, 0, 0, 100, 0, 0, ""])
            elif p.group == "ADMIN" and p.employee_id != "990068":
                pct = {a: int(round(v / p.base_salary * 100)) for a, v in p.columns.items()}
                if p.employee_id == "990061":  # scenario 6
                    pct = {"ADM": 50, "LAB": 50}
                if p.employee_id == "990062":
                    pct = {"LAB": 30, "GRH": 30, "NUR": 40}
                legacy.append([p.employee_id, p.full_name] + [pct.get(a, 0) for a in ("LAB", "GRH", "NUR", "SAL", "ADM")] + [""])
        self.write_table(self.out / "shared" / "legacy_percentages.xlsx",
                         ["employee_id", "name", "LAB", "GRH", "NUR", "SAL", "ADM", "note"], legacy, "percentages")

        # 2026-09: base book and journal summary
        sep_people = [p for p in self.people if p.group != "FIELD_NOISSS" and p.hire_date <= dt.date(2026, 9, 30)]
        employees = [to_employee(p) for p in sep_people]
        write_book(self.out / "2026-09" / "book_092026.xlsx", Month(2026, 9), self.params, employees, lines=None,
                   control={"status": "OK", "note": "Base book (synthetic): master data only"}, sources=[])
        self.write_json(self.out / "2026-09" / "journal_summary_092026.json",
                        {"period": "092026", "last_field_cut": "2026-09-24", "entries": []})

        for month in (oct_, nov):
            inbox = self.out / month.iso / "inbox"
            gen_day = dt.datetime(month.next().year, month.next().month, 1, 9, 10)
            label = f"{month.name.title()} {month.year}"
            for group, kind, fname in (("LAB", "LAB OPERATORS", "LAB operators payroll"),
                                       ("GNO", "GREENHOUSE & NURSERY OPERATORS", "Greenhouse and nursery payroll")):
                rows = self.monthly_register(month, group)
                self.write_pdf(inbox / f"{fname} {label}.pdf", kind, month.first, month.last,
                               gen_day + dt.timedelta(minutes=7 if group == "GNO" else 0), rows)
            for group, kind, fname in (("ADMIN", "ADMINISTRATIVE STAFF", "Admin payroll"),
                                       ("SECURITY", "SECURITY STAFF", "Security payroll")):
                rows = self.excel_register(month, group)
                fixed = 13 if (group == "ADMIN" and month == nov) else None  # scenario 4
                self.write_excel(inbox / f"{fname} {label}.xlsx", kind, month, gen_day + dt.timedelta(hours=1),
                                 rows, total_last_row=fixed)
            erp_rows = self.erp_extract(inbox / f"erp_extract_{month.mmyyyy}.json", month.first, month.last)
            self.legacy_export(inbox / f"activities_export_{month.mmyyyy}.xlsx", erp_rows, stale=(month == nov))

        for cut in catorcena_cuts(self.params.anchor_cut, START, END):
            folder = self.out / Month(cut.year, cut.month).iso / "inbox"
            start, end = catorcena_period(cut)
            generated = dt.datetime.combine(cut + dt.timedelta(days=1), dt.time(16, 5))
            name = f"Field crew register to {cut.isoformat()}.pdf"
            if cut == dt.date(2026, 11, 5):  # scenario 2: two versions, the newer one is the corrected one
                self.write_pdf(folder / f"Field crew register to {cut.isoformat()} FINAL.pdf", "FIELD CREW",
                               start, end, generated.replace(hour=7, minute=42), self.field_register(cut, "old"))
                name = f"Field crew register to {cut.isoformat()} FINAL (2).pdf"
            self.write_pdf(folder / name, "FIELD CREW", start, end, generated, self.field_register(cut))

        # scenario 7: October's LAB register copied by mistake into November's folder
        src = self.out / oct_.iso / "inbox" / f"LAB operators payroll {oct_.name.title()} {oct_.year}.pdf"
        shutil.copyfile(src, self.out / nov.iso / "inbox" / "LAB operators payroll (copy).pdf")
        # December: only the register to 3 Dec and the ERP rows of 1-3 Dec (used by the notebook)
        self.erp_extract(self.out / dec.iso / "inbox" / "erp_extract_122026.json", dec.first, END)

        self.write_json(self.out / oct_.iso / "demo_answers_102026.json", {
            "period": "102026",
            "hires": [],
            "terminations": [{"employee_id": "990043", "confirmed": True, "date": "2026-10-09"}],
            "subsidies": [{"employee_id": "990020", "status": "continues"}],
            "adjustments": [],
        })
        hire = self.by_id("990068")
        self.write_json(self.out / nov.iso / "demo_answers_112026.json", {
            "period": "112026",
            "hires": [{"employee_id": "990068", "isss_number": self.number(), "institution": "MAX",
                       "hire_date": hire.hire_date.isoformat(), "confirmed": True}],
            "terminations": [{"employee_id": "990038", "confirmed": True, "date": "2026-11-12"}],
            "subsidies": [{"employee_id": "990020", "status": "continues"}],
            "adjustments": [{"employee_id": "990068", "confirmed": True}],
        })
        print(f"synthetic data written to {self.out.relative_to(ROOT) if self.out.is_relative_to(ROOT) else self.out}")


def split_columns(total: Decimal, shares: dict) -> dict[str, Decimal]:
    keys = list(shares)
    s = sum(Fraction(str(v)) for v in shares.values())
    out, acc = {}, ZERO
    for k in keys[:-1]:
        out[k] = money(Fraction(str(total)) * Fraction(str(shares[k])) / s)
        acc += out[k]
    out[keys[-1]] = total - acc
    return out


def to_employee(p: Person) -> Employee:
    method = {"LAB": "PAYROLL", "GNO": "PAYROLL", "FIELD": "HOURS", "ADMIN": "ADMIN", "SECURITY": "ADMIN"}[p.group]
    if p.subsidy:
        method = "SUBSIDY"
    return Employee(employee_id=p.employee_id, dui=p.dui, isss_number=p.isss_number, institution=p.institution,
                    first_name=p.first_name, second_name=p.second_name, first_surname=p.first_surname,
                    second_surname=p.second_surname, married_surname=p.married_surname, group=p.group,
                    method=method, base_salary=p.base_salary, active=True, hire_date=p.hire_date,
                    termination_date=None, subsidy=p.subsidy)


def set_props(wb: Workbook):
    wb.properties.creator = "synthetic-data-generator"
    wb.properties.lastModifiedBy = "synthetic-data-generator"
    wb.properties.created = FIXED_TS
    wb.properties.modified = FIXED_TS


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", type=Path, default=ROOT / "data" / "synthetic")
    args = ap.parse_args(argv)
    Generator(args.seed, args.out.resolve()).run()


if __name__ == "__main__":
    main()
