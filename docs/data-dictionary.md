# Data dictionary

All data in this repository is **synthetic** and reproducible with
`python scripts/generate_synthetic_data.py --seed 42` (or `payroll generate-data`).
Names come from Faker `es_MX` with a fixed seed; every identifier (employee ID, DUI, ISSS number,
employer document, production orders) starts with `99`. Account and distribution-rule codes are
fictitious.

## Folder layout (`data/synthetic/`)

| Path | Content |
|---|---|
| `shared/contracts.xlsx` | Contract data: employee ID, DUI, names, group, base salary, hire date. No affiliation data. |
| `shared/legacy_percentages.xlsx` | The legacy split table (percent by area per person, with a note). |
| `2026-09/book_092026.xlsx` | Base book: master data of everybody active in September. |
| `2026-09/journal_summary_092026.json` | Last field-crew period already booked (`last_field_cut: 2026-09-24`). |
| `2026-10/inbox/`, `2026-11/inbox/` | The month's "HR inbox": registers, ERP extract, legacy activity export. |
| `2026-12/inbox/` | Field-crew register to 2026-12-03 (booked in November's run) and ERP rows of 1–3 Dec. |
| `2026-MM/demo_answers_MMYYYY.json` | The person's answers to the proposed changes, used by `payroll demo`. |

## People (November: 50 declared)

| Group | Code | Declared | IDs |
|---|---|---|---|
| Laboratory operators | `LAB` | 20 (19 paid + 1 ISSS subsidy) | 990001–990020 |
| Greenhouse & nursery operators | `GNO` | 8 | 990021–990028 |
| Field crew with ISSS | `FIELD` | 12 (13 in October) | 990031–990043 |
| Field crew without ISSS | — | not declared (informative list) | 990051–990053 |
| Administrative staff (2 in sales) | `ADMIN` | 8 (7 in October) | 990061–990068 |
| Security staff | `SECURITY` | 2 | 990071–990072 |
| Transport line | — | not declared | (no ID) |

## ERP activity extract (`erp_extract_MMYYYY.json`)

The simulated response of the read-only connector tool `operator_hours_report`:

```json
{"tool": "operator_hours_report",
 "params": {"date_from": "2026-11-01", "date_to": "2026-11-30", "group_by": "detail"},
 "rows": [{"date": "...", "employee_id": "...", "operator": "...", "production_order": "...",
           "product": "...", "description": "...", "batch": "...", "activity": "...",
           "area": "LAB|GRH|NUR|''", "initial_qty": 0, "final_qty": 0, "minutes": 0}]}
```

* One or more rows per person and working day (Monday to Saturday), with **exact minutes** (not
  multiples of 60).
* Areas: `LAB` laboratory (subculture, rooting, media prep, initiation), `GRH` greenhouse
  (transplant, acclimatization, hardening), `NUR` nursery (irrigation, packing, potting, weeding).
* `ABSENTEEISM` rows (area empty, 480 minutes) mark absences; they never count as worked minutes.
* Field crew change area mix from one 14-day period to the next, so their real split moves away
  from the fixed 10/30/60 rule.

The legacy export (`activities_export_MMYYYY.xlsx`) has the same columns.

## PDF registers (laboratory, greenhouse & nursery, field crew)

Header lines: company, `Payroll register: <TYPE>`, `Period: <from> to <to>`, `Generated: <date time>`.
Columns:

| Column | Meaning |
|---|---|
| `employee_id`, `name` | Person (the transport line has no ID) |
| `hours_lab`, `hours_grh`, `hours_nur` | Printed hours by area (2 decimals), consistent with the activity log of the period |
| `regular_pay` | Monthly salary (monthly registers) or minutes x hourly rate / 60 (field crew) |
| `overtime_pay`, `night_premium`, `bonus` | Extras |
| `vacation_premium` | Statutory 30 % vacation premium paid in the period |
| `per_diem` | Per diem (included in the declared amount while `subtract_per_diem: false`) |
| `total` | Gross of the row |
| `isss_withheld`, `afp_withheld`, `income_tax` | Withholdings (income tax uses a simplified, fictitious table) |
| `advances` | Advances deducted |
| `net_pay` | `total - isss - afp - tax - advances` |

A `TOTAL` row is printed at the end; the rows must add up to it to the cent.

## Excel registers (administrative and security staff)

Rows 1–4: header text (same lines as the PDFs). Row 6: column names. Data from row 7, then a
`TOTAL` row with `=SUM(...)` formulas. Columns: `employee_id, name, cost_center_legacy, LAB, GRH,
NUR, SAL, ADM, bonus, commission, total, isss_withheld, afp_withheld, income_tax, advances,
net_pay`. The area columns hold the nominal salary by area.

## Deliberate scenarios

| # | Scenario | Where | Caught by |
|---|---|---|---|
| 1 | Legacy activity export stale (4 rows corrected in the ERP after the export) | Nov | validation 4 |
| 2 | Two versions of the field-crew register to 2026-11-05 (the newer one fixes a bonus) | Nov | validation 2 |
| 3 | Administrative hire on 2026-11-16 without ISSS number or pension institution (990068) | Nov | validation 5 / changes |
| 4 | Admin register TOTAL block with a fixed range that leaves out that new row | Nov | validation 6 |
| 5 | Legacy cost centre `ADM` but area columns `NUR` (990063) | Oct, Nov | validation 7 |
| 6 | Legacy percentages that differ from the register columns (990061, 990062) | Oct, Nov | validation 8 |
| 7 | October's laboratory register copied into November's folder | Nov | validation 1 |
| 8 | Field-crew member who stops coming on 2026-11-12 (990038) | Nov | probable termination |
| 9 | Maternity subsidy that continues (990020, code 12; in the legacy table with a note) | Oct, Nov | changes / allocation |
| 10 | Laboratory operator with 3 unpaid days: amount below base salary (990007, code 05) | Nov | rules |
| 11 | Termination confirmed in October (990043), inactive in November | Oct → Nov | book carry-over |
| 12 | Greenhouse & nursery operator without printed hours (990025) | Nov | journal split fallback |

## Outputs (`output/YYYY-MM/`, copied to `docs/sample-output/` for November)

| File | Content |
|---|---|
| `review_MMYYYY.json` | Files chosen and discarded (with reasons), warnings, decisions, proposals, confirmed changes |
| `minutes_by_area_MMYYYY.csv` | Calendar-month minutes per person and area, absences, last activity |
| `changes_proposed.xlsx` (`PROPOSALS`) / `changes_confirmed.json` | Proposals and the confirmed changes |
| `MMYYYY.csv` | SPU upload file (21 columns) |
| `book_MMYYYY.xlsx` | `PARAMS`, `EMPLOYEES` (with formulas), `CONTROL`, `SOURCES` |
| `filing_summary_MMYYYY.json` | Status, totals, codes, exclusions, validator and verification results |
| `portal_detail_MMYYYY.xlsx` | Simulated per-person contribution detail |
| `allocation_MMYYYY.xlsx` / `allocation_summary_MMYYYY.json` | Weights, bases, amounts, contributions entry, reconciliation |
| `journal_entries_MMYYYY.xlsx` / `journal_summary_MMYYYY.json` | One sheet per entry + `FIXED_VS_HOURS` |
| `fixed_vs_hours_MMYYYY.json` | MIX01 vs hours split, in % and USD, per entry |
| `guide_MMYYYY.pdf` | The monthly guide |
