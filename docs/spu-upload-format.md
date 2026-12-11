# SPU upload file format

Source: the public structure published by El Salvador's financial regulator for the *Planilla Única*
upload, *"Estructura del archivo de carga"* (see [references.md](references.md)). This page
summarises it in English as implemented in [`filing/spu_csv.py`](../src/payroll_automation/filing/spu_csv.py).

## File rules

* CSV, **UTF-8**, comma separator, **no quotes**.
* **No header row**; exactly **21 columns**; no trailing comma (a trailing separator is the most
  common cause of the "the file must have 21 columns" error).
* Numbers with a **dot** and **two decimals**.
* Optional fields keep their position (empty or 0, as each field requires).
* Field lengths are maximums; no padding.
* File name: this project uses `MMYYYY.csv`; the name must not exceed **25 characters**.

## Fields

| # | Field | Max length | Value in this project |
|---|---|---|---|
| 1 | Employer document (NIT or DUI) | 14 | `99999999999999` |
| 2 | Employer ISSS number | 9 | `999999999` |
| 3 | Period (`mmyyyy`) | 6 | e.g. `112026` |
| 4 | Workplace number | 3 | `001` |
| 5 | Employee document number | 20 | synthetic DUI `99xxxxxxx` |
| 6 | Document type | 2 | `01` (DUI) |
| 7 | Employee ISSS number | 9 | synthetic `99xxxxxxx`, or `000000000` |
| 8 | Pension institution | 3 | `COF` (AFP Confía) or `MAX` (AFP Crecer) |
| 9–13 | First name, second name, first surname, second surname, married surname | 40 each | upper case, accents and ñ kept |
| 14 | Salary | 9 | 2 decimals |
| 15 | Additional pay | 9 | above 0 only with code 02; otherwise `0.00` |
| 16 | Vacation amount | 9 | `0.00` |
| 17 | Days | 2 | 1 to the days of the month |
| 18 | Hours | 2 | `spu_daily_hours` (daily hours, 8) |
| 19 | Vacation days | 2 | `0` |
| 20 | Observation code 1 | 2 | from the catalog |
| 21 | Observation code 2 | 2 | from the catalog, or `00` |

## Observation codes used

| Code | Meaning |
|---|---|
| 01 | No changes from the previous month |
| 02 | Additional pay (allows a value in field 15) |
| 05 | Leave: fewer days than calendar days |
| 06 | Sick leave: fewer days than calendar days |
| 07 | Termination in the month |
| 08 | Hire or re-hire |
| 12 | Employer contributions during an ISSS subsidy |

The public catalog has more codes (apprentices, pensioners, vacations, special regimes); the
validator rejects any code this process does not use.

Document types in the public catalog: `01` DUI, `02` passport, `03` minor's ID, `04` residence card.
Pension institutions: `COF` AFP Confía, `MAX` AFP Crecer, `ISP` and `ISS` (public pension units).

## Validator

`spu_csv.validate(path, month, params)` checks file name and length, BOM, quotes, 21 columns,
trailing commas, field lengths, digit-only identifiers, period, catalogs, upper-case names, money
format, additional pay only with code 02, zero vacation fields, days within the month and hours.
