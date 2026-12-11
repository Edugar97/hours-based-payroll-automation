# Business rules

Every number below is a parameter in [`config/params.yaml`](../config/params.yaml). Statutory rates
are as published (see [references.md](references.md)); verify them before any real use.

## 1. Money and rounding

* Money is `decimal.Decimal`, never `float`. Minutes x rate uses `fractions.Fraction` and is rounded
  once, at the end.
* Rounding is Excel's `ROUND(x, 2)`: half a cent goes away from zero (`ROUND_HALF_UP`).
  `50 min x 2.13 / 60 = 1.775 -> 1.78`. Python's `round(1.775, 2)` gives `1.77`, because the float
  `1.775` is really `1.77499999...` and `round` uses banker's rounding.
* Hourly rate = `ROUND(min_monthly_wage / 192, 2)` = `ROUND(408.80 / 192, 2)` = **2.13**.

## 2. Groups and method per person

| Group | Method | Declared amount |
|---|---|---|
| Laboratory operators; greenhouse & nursery operators (monthly PDF registers) | `PAYROLL` | Sum of the `total` column of their rows in the registers from the 1st to the last day of the month, per diem included (`subtract_per_diem: false`). |
| Field crew (14-day PDF registers) | `HOURS` | Minutes of the **calendar month** in the activity log, without `ABSENTEEISM`, x hourly rate / 60, **plus** bonus + night premium + vacation premium (the statutory 30 %) of the periods **whose cut-off falls in the month**. |
| Administrative and security staff (Excel) | `ADMIN` | Accrued income: salary = sum of the area columns (nominal); additional pay = bonus + commission. |
| ISSS subsidy (maternity or sick leave) | `SUBSIDY` | 35.00, codes `12` and `00`, full days of the month. |

Not declared (informative list): field crew without ISSS withholding in their register, and the
transport line.

**Calendar month vs pay period.** A field-crew member on the period 20/11–03/12 declares in November
the minutes worked from 20 to 30 November, although they are paid on 3 December. Premiums follow
the period paid in the month (the one whose cut-off date falls in it).

## 3. From the amount to salary, additional pay, days and codes

* `base_salary` comes from the master data (field crew: the minimum wage).
* Amount ≥ base: salary = base; additional pay = difference; days = days of the month;
  code 1 = `02` if there is additional pay, else `01`.
* Amount < base: salary = amount; additional pay = 0; code 1 = `05`;
  days = `INT(amount / (minimum wage / days of month)) - 1`, at least 1.
* Hire: code 2 = `08` with the contract date. An administrative hire mid-month carries the days
  from the hire date and code 1 = `05`.
* Termination: code 2 = `07`. From the next month the person is inactive automatically.
* Code 2 = `00` when unused. Vacation amount and days always 0.

## 4. Changes (a person confirms)

The system proposes; a person confirms (`changes_proposed.xlsx` → `changes_confirmed.json`).

* **Hires**: in a register or in contracts and not in last month's book. Need ISSS number (9 digits)
  and institution (COF or MAX). If somebody already in the book lacks affiliation, the system first
  looks in the CSV uploaded last month. If not found: `000000000` and `BLOCKED`.
* **Probable terminations**: field crew whose month minutes are < 0.5 x the crew median **and** whose
  last activity is before month end (date = last activity); and anybody active last month who is in
  no register.
* **Subsidies**: starts, continues or ends.
* **Adjustments**: administrative hire mid-month.

## 5. Allocation of ISSS, AFP and INCAF

1. **Weight by area of each person.** With ERP minutes: minutes per area / total. Without minutes:
   the legacy percentage table; if not there, the admin register's area columns (with a note).
   Existing percentages are not touched. For administrative staff `admin_split_source` decides:
   `payroll_columns` (recommended: contributions and salaries are then split the same way) or
   `legacy_percentages`. No source: `REVIEW`, exit code 2.
2. **Base by area** = Σ (salary + additional pay) x weight. ISSS and INCAF use a base capped at
   1,000.00 per person. AFP goes per institution, only with people who contribute to it.
3. **Amount by area** = institution total in the portal detail x area base / total base, to the cent.
   The rounding difference (below 1.00) goes to the area with the largest base.
4. **Entry**: debits by area (employee + employer contribution, and INCAF) with their distribution
   rule (`5102-02` production, `6101-02` administration, `6102-02` sales); credits by institution:
   `2105-01` ISSS with INCAF, `2105-02` AFP Confía, `2105-03` AFP Crecer. It must balance and its
   totals must equal the detail.
5. **Reconciliation**: portal detail vs generated CSV, person by person (IDs, salary, additional pay,
   days and codes). If they differ, what was uploaded wins, and the report says what to update in the
   changes and in the book, because the book is next month's base.

Simplification of the simulated portal (`portal_sim.py`): a code-12 line only carries the employer
AFP contribution.

### Accounting design

Employee ISSS and AFP enter through the contributions entry (debit expense, credit payable for the
whole institution amount). The payroll entries therefore carry only **net pay + income tax**.
Together, both entries add up to gross pay plus employer contributions:

```
payroll entries:        net + income tax                     = gross - employee ISSS - employee AFP
contributions entry:    employee + employer ISSS, AFP, INCAF
sum                     gross + employer contributions (+ INCAF)
```

## 6. Payroll journal entries

Single-area distribution rules: `LAB` Laboratory, `GRH` Greenhouse, `NUR` Nursery, `SAL` Sales,
`ADM` Administration. `MIX01` (10/30/60) is never used in an entry.

| Entry | Debit | Credit |
|---|---|---|
| Laboratory | `5102-01` = net + income tax, rule `LAB` | `2104-03` income tax, `2107-01` net, both with `LAB` |
| Greenhouse & nursery | `5102-01` split with each person's printed LAB/GRH/NUR hours (no hours: the register's hours, with a warning) | `2104-03`, `2107-01` without rule |
| Security | `5102-01`, 100 % `security_area` (`NUR`) | `2104-03`, `2107-01` |
| Administrative | net per person by area columns: LAB/GRH/NUR → `5102-01`, ADM → `6101-01`, SAL → `6102-01`; commissions → `6102-06 SAL` | `2107-01` |
| Administrative income tax (txn code 11) | each person's tax with the same split | `2104-03` |
| One per field-crew period | split as greenhouse & nursery | `2104-03`, `2107-01` |

Field-crew periods booked: cut-off after the last one booked last month (from last month's journal
summary) and on or before `--as-of`, whether the file is in the month's folder or the next one.

Common rules: entry net = net before advances and without per diem; date = last day of the month
(field crew: cut-off date); comment like `LAB PAYROLL NOVEMBER 2026` or
`FIELD CREW PAYROLL TO 2026-11-05`; transaction code 3 (income tax entry: 11); lines rounded to cents
with the difference on the last debit line; every entry balances and equals its register.

## 7. Chart of accounts (fictitious)

| Account | Name |
|---|---|
| 5102-01 | Production labor – wages |
| 5102-02 | Production labor – social security |
| 6101-01 / 6101-02 | Administrative salaries / Administrative – social security |
| 6102-01 / 6102-02 / 6102-06 | Sales salaries / Sales – social security / Sales commissions |
| 2104-03 | Income tax withheld payable |
| 2105-01 | ISSS & INCAF payable |
| 2105-02 / 2105-03 | AFP Confía payable / AFP Crecer payable |
| 2107-01 | Net wages payable |
