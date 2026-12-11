"""Activity log from the ERP (read-only connector) and its check against the legacy export.

In production the rows come from the read-only MCP tool ``operator_hours_report(date_from,
date_to, group_by)``. Here the connector's response is a JSON file with the same shape
(``erp_extract_MMYYYY.json``). The SQL that produces these minutes from standard SAP Business One
tables is in ``erp/sql/activity_minutes_sap_b1_hana.sql``.
"""

from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

ROW_FIELDS = ["date", "employee_id", "operator", "production_order", "product", "description", "batch",
              "activity", "area", "initial_qty", "final_qty", "minutes"]


def load_extract(path: Path) -> tuple[dict, pd.DataFrame]:
    with open(path, encoding="utf-8") as fh:
        payload = json.load(fh)
    if payload.get("tool") != "operator_hours_report":
        raise ValueError(f"{path.name}: not an operator_hours_report response")
    df = pd.DataFrame(payload["rows"], columns=ROW_FIELDS)
    return payload.get("params", {}), _normalise(df)


def load_legacy_export(path: Path) -> pd.DataFrame:
    df = pd.read_excel(path, sheet_name=0, dtype={"employee_id": str, "production_order": str, "batch": str})
    return _normalise(df)


def _normalise(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["date"] = pd.to_datetime(df["date"]).dt.date
    df["employee_id"] = df["employee_id"].astype(str)
    df["area"] = df["area"].fillna("").astype(str)
    df["activity"] = df["activity"].fillna("").astype(str)
    df["minutes"] = df["minutes"].astype(int)
    return df


@dataclass
class MinutesSummary:
    """Minutes per person and area for a date range, without the absence activity."""

    by_area: dict[str, dict[str, int]]
    last_activity: dict[str, dt.date]
    names: dict[str, str]
    absent_minutes: dict[str, int]

    def total(self, employee_id: str) -> int:
        return sum(self.by_area.get(employee_id, {}).values())


def summarize(df: pd.DataFrame, start: dt.date, end: dt.date, absent: str = "ABSENTEEISM") -> MinutesSummary:
    window = df[(df["date"] >= start) & (df["date"] <= end)]
    is_absent = window["activity"] == absent
    worked = window[~is_absent]
    by_area: dict[str, dict[str, int]] = {}
    for (emp, area), minutes in worked.groupby(["employee_id", "area"])["minutes"].sum().items():
        by_area.setdefault(emp, {})[area] = int(minutes)
    last = {emp: d for emp, d in worked.groupby("employee_id")["date"].max().items()}
    names = {emp: n for emp, n in window.groupby("employee_id")["operator"].first().items()}
    absent_m = {emp: int(m) for emp, m in window[is_absent].groupby("employee_id")["minutes"].sum().items()}
    return MinutesSummary(by_area=by_area, last_activity=last, names=names, absent_minutes=absent_m)


def compare_minutes(erp: pd.DataFrame, export: pd.DataFrame) -> list[dict]:
    """Validation 4: minutes per operator in the ERP vs the legacy export."""
    a = erp.groupby("employee_id")["minutes"].sum()
    b = export.groupby("employee_id")["minutes"].sum()
    names = erp.groupby("employee_id")["operator"].first().to_dict()
    out = []
    for emp in sorted(set(a.index) | set(b.index)):
        ma, mb = int(a.get(emp, 0)), int(b.get(emp, 0))
        if ma != mb:
            out.append({"employee_id": emp, "operator": names.get(emp, ""), "erp_minutes": ma,
                        "export_minutes": mb, "difference": ma - mb})
    return out
