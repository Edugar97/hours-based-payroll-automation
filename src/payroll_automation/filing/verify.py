"""Independent verification (validation 9).

Recomputes every CSV line from the book's inputs with a second, vectorised implementation in
pandas that works in integer cents and does not import ``rules.py``. Any difference, to the cent,
turns the filing into REVIEW (exit code 2). If LibreOffice (``soffice``) is installed, the book is
also recalculated headless and its formula results are compared; otherwise that is noted.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd
from openpyxl import load_workbook

from .spu_csv import read_csv


def _cents(series: pd.Series) -> pd.Series:
    return (pd.to_numeric(series, errors="coerce").fillna(0) * 100).round().astype("int64")


def recompute(book: Path) -> pd.DataFrame:
    wb = load_workbook(book, read_only=True)
    params = {r[0]: r[1] for r in wb["PARAMS"].iter_rows(min_row=2, values_only=True)}
    rows = list(wb["EMPLOYEES"].iter_rows(values_only=True))
    wb.close()
    df = pd.DataFrame(rows[1:], columns=rows[0])
    df = df[df["salary"].notna()].copy()  # only lines declared this month carry formulas
    days_m = int(params["days_in_month"])
    minw = int(round(float(params["min_monthly_wage"]) * 100))
    subsidy = int(round(float(params["subsidy_declared_amount"]) * 100))
    rate = int(round(float(params["hourly_rate"]) * 100))

    method = df["method"].astype(str).to_numpy()
    amount = _cents(df["amount"]).to_numpy()
    base = _cents(df["base_salary"]).to_numpy()
    adm_sal = _cents(df["admin_salary"]).to_numpy()
    adm_add = _cents(df["admin_additional"]).to_numpy()
    hire = df["hire_in_month"].fillna(False).astype(bool).to_numpy()
    hire_days = pd.to_numeric(df["hire_days"]).fillna(0).astype(int).to_numpy()
    term = df["termination_in_month"].fillna(False).astype(bool).to_numpy()
    minutes = pd.to_numeric(df["minutes"]).fillna(0).astype("int64").to_numpy()
    premiums = _cents(df["premiums"]).to_numpy()

    is_sub, is_adm, is_hours = method == "SUBSIDY", method == "ADMIN", method == "HOURS"
    full = amount >= base
    # HOURS amounts: minutes x rate / 60 with the half cent rounded up, in integers
    hours_amount = (minutes * rate * 2 + 60) // 120 + premiums
    low_days = np.maximum(1, (amount * days_m) // minw - 1)

    out = pd.DataFrame({
        "employee_id": df["employee_id"].astype(str).to_numpy(),
        "dui": df["dui"].astype(str).to_numpy(),
        "salary": np.select([is_sub, is_adm, full], [subsidy, adm_sal, base], amount),
        "additional": np.select([is_sub, is_adm, full], [0, adm_add, amount - base], 0),
        "days": np.select([is_sub, is_adm & hire, is_adm, full], [days_m, hire_days, days_m, days_m], low_days),
        "code1": np.select([is_sub, is_adm & hire, is_adm & (adm_add > 0), is_adm, full & (amount > base), full],
                           ["12", "05", "02", "01", "02", "01"], "05"),
        "code2": np.select([is_sub, term, hire], ["00", "07", "08"], "00"),
        "hours_amount_ok": np.where(is_hours, hours_amount == amount, True),
    })
    return out


def compare(book: Path, csv_path: Path) -> list[str]:
    expected = recompute(book)
    got = {r[4]: r for r in read_csv(csv_path)}
    diffs = []
    for r in expected.itertuples(index=False):
        line = got.get(r.dui)
        if line is None:
            diffs.append(f"{r.employee_id}: in the book but not in the CSV")
            continue
        checks = {
            "salary": (int(round(float(line[13]) * 100)), int(r.salary)),
            "additional": (int(round(float(line[14]) * 100)), int(r.additional)),
            "days": (int(line[16]), int(r.days)),
            "code1": (line[19], r.code1),
            "code2": (line[20], r.code2),
        }
        for name, (a, b) in checks.items():
            if a != b:
                diffs.append(f"{r.employee_id}: {name} CSV={a} independent={b}")
        if not r.hours_amount_ok:
            diffs.append(f"{r.employee_id}: HOURS amount does not equal minutes x rate / 60 + premiums")
    if len(got) != len(expected):
        diffs.append(f"CSV has {len(got)} lines, the book declares {len(expected)}")
    return diffs


def libreoffice_check(book: Path, csv_path: Path) -> tuple[str, list[str]]:
    """Recalculate the book's formulas with LibreOffice when available."""
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        return "skipped", ["LibreOffice (soffice) not found: the book's formulas were not recalculated; "
                           "the independent pandas check still ran"]
    with tempfile.TemporaryDirectory() as tmp:
        try:
            subprocess.run([soffice, "--headless", "--convert-to", "xlsx", "--outdir", tmp, str(book)],
                           check=True, capture_output=True, timeout=120)
        except (subprocess.SubprocessError, OSError) as exc:
            return "skipped", [f"LibreOffice recalculation failed: {exc}"]
        wb = load_workbook(Path(tmp) / book.name, data_only=True, read_only=True)
        rows = list(wb["EMPLOYEES"].iter_rows(values_only=True))
        wb.close()
    header = list(rows[0])
    got = {r[4]: r for r in read_csv(csv_path)}
    diffs = []
    for r in rows[1:]:
        d = dict(zip(header, r, strict=False))
        if d.get("salary") is None or str(d["dui"]) not in got:
            continue
        line = got[str(d["dui"])]
        if f"{float(d['salary']):.2f}" != line[13] or f"{float(d['additional_pay']):.2f}" != line[14] \
                or str(int(d["days"])) != line[16] or str(d["code1"]) != line[19] or str(d["code2"]) != line[20]:
            diffs.append(f"{d['employee_id']}: Excel formulas differ from the CSV")
    return ("ok" if not diffs else "differences"), diffs
