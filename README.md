# Hours-based payroll automation

**Minute-exact hours from the ERP turned into El Salvador's ISSS/AFP filing, cost allocated by real hours, and SAP Business One journal entries, run by an AI agent with people at the checkpoints.**

[![Python 3.13](https://img.shields.io/badge/python-3.13-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![CI](https://github.com/Edugar97/hours-based-payroll-automation/actions/workflows/ci.yml/badge.svg)](https://github.com/Edugar97/hours-based-payroll-automation/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
![Data: synthetic](https://img.shields.io/badge/data-synthetic-8E6BB0)

> **This is a clean-room re-implementation, on synthetic data, of a system I run in production** at an
> agro-industrial company in El Salvador (tissue-culture laboratory, greenhouse and nursery). No
> company code or data is in this repository: every name, ID, amount and minute is generated with a
> fixed seed, and account and distribution-rule codes are fictitious.

## TL;DR

- **8–10 h of manual work a month down to ~1.5–2 h of people's time** (estimate, to be measured at the next close): 72–102 h a year back.
- **First month in production: 0 differences** between the generated file and what the government portal accepted, the allocation balanced to the cent, and 8 journal entries ready with single-area distribution rules.
- **6 findings caught before anything reached the ERP**, and the old fixed allocation percentage turned out to be more than 10 points away from real hours in at least one pay period.

## The problem

Every month, about 50 people in 4 groups have to be declared to the social-security system (ISSS and
the pension funds, AFP) through the government's **Single Payroll System (SPU)**, and the cost has to be
booked by area in SAP Business One.

| | Before | After |
|---|---|---|
| Inputs | ~10 files in 5 folders, gathered by hand | Picked, version-checked and validated by the process |
| Field crew | Paid every 14 days (*catorcena*), declared by calendar month: worked out by hand | Calendar-month minutes straight from the ERP activity log |
| Cost allocation | One fixed percentage for every greenhouse and field payroll | Each person's real hours per area |
| Knowledge | In one person's head | Written rules, a skill for the agent, tests |
| Checks | Visual | 10 automatic validations, an independent second implementation, regression tests |
| People's time | 8–10 h a month | ~1.5–2 h a month (estimate) |

## The solution

```mermaid
flowchart LR
    A[HR inbox<br/>PDF and Excel registers] --> D[discover<br/>choose and validate files]
    E[(SAP B1<br/>read-only connector)] --> X[extract-activities<br/>minute-exact log]
    D --> C[changes<br/>proposals]
    X --> C
    C --> H{{"👤 HR answers<br/>affiliation, terminations, subsidies"}}
    H --> F[build-filing<br/>SPU CSV + book with formulas<br/>+ independent check]
    F --> U{{"👤 upload to the SPU portal"}}
    U --> P[allocate<br/>ISSS, AFP, INCAF by area<br/>+ reconciliation]
    D --> J[journal-entries<br/>one per register]
    P --> G[guide<br/>monthly PDF]
    J --> G
    G --> R{{"👤 review and record<br/>entries in the ERP"}}
```

Hexagons are the steps that stay human. Everything else runs as `payroll <command>`, driven in
production by a Claude agent (see [Human-in-the-loop](#human-in-the-loop-and-the-ai-agent)).

## The hours engine

The core of the project: everything starts from **minutes**, not hours, and not percentages.

### 1. Minute-exact hours

The ERP stores every activity of every operator (subculture, rooting, transplant, acclimatization,
irrigation, packing...) with its minutes. In the synthetic log, 97 % of the rows are not whole hours.
The process never rounds to hours before computing money: it multiplies minutes by the hourly rate
(`ROUND(408.80 / 192, 2) = 2.13`) and divides by 60, rounding **once**.

### 2. Calendar month vs *catorcena*

Field crew are paid every 14 days but must be declared per calendar month. A period that crosses the
month end is split: minutes go to the month in which they were worked; premiums (bonus, night premium,
vacation premium) follow the period whose **cut-off date** falls in the month.

```mermaid
gantt
    title 14-day pay periods vs calendar months (synthetic calendar)
    dateFormat YYYY-MM-DD
    axisFormat %d %b
    section Calendar
    October 2026            :done, 2026-10-01, 2026-10-31
    November 2026           :active, 2026-11-01, 2026-11-30
    section Pay periods
    to 08 Oct               :p1, 2026-09-25, 2026-10-08
    to 22 Oct               :p2, 2026-10-09, 2026-10-22
    to 05 Nov (crosses)     :crit, p3, 2026-10-23, 2026-11-05
    to 19 Nov               :p4, 2026-11-06, 2026-11-19
    to 03 Dec (crosses)     :crit, p5, 2026-11-20, 2026-12-03
```

A worker on the period 20 Nov – 3 Dec declares in **November** the minutes worked from 20 to 30
November, although they are paid on 3 December.

### 3. Hours → allocation, instead of a fixed percentage

The old practice booked every greenhouse and field-crew payroll with one fixed rule, `MIX01` =
10 % laboratory / 30 % greenhouse / 60 % nursery. Now each person's cost is split with **their own
hours** per area, printed on the same register, and contributions (ISSS, AFP, INCAF) are split with
each person's ERP minutes.

![Labour cost by area: fixed rule vs real hours](docs/img/fixed_vs_hours_allocation.png)

Synthetic data, `payroll demo`:

| Entry | Hours split LAB / GRH / NUR (%) | Max gap vs 10/30/60 (points) | Effect vs fixed rule, LAB / GRH / NUR (USD) |
|---|---|---|---|
| Greenhouse & nursery, Nov 2026 | 9 / 47 / 44 | 17 | −33.02 / +642.66 / −609.64 |
| Field crew to 2026-10-08 | 11 / 48 / 42 | 18 | +21.00 / +576.99 / −597.99 |
| Field crew to 2026-10-22 | 20 / 44 / 36 | 24 | +305.40 / +434.41 / −739.81 |
| Field crew to 2026-11-05 | 8 / 40 / 53 | 10 | −66.86 / +282.86 / −216.00 |
| Field crew to 2026-11-19 | 26 / 41 / 33 | 27 | +477.19 / +334.59 / −811.78 |
| Field crew to 2026-12-03 | 10 / 31 / 59 | 1 | −4.74 / +25.60 / −20.86 |

![Share of each person's minutes by area](docs/img/hours_share_by_worker.png)

### 4. Hours → detection

The same minutes power two controls:

- **Probable terminations.** A field-crew member whose month minutes are below half the crew median
  *and* whose last activity is before month end is proposed as a termination (code `07`), dated at the
  last activity. A person confirms it before it goes into the file. In the synthetic November, one
  worker stops on 12 Nov and is flagged with 4,926 minutes against a median of 12,193.5.
- **Stale exports.** Minutes per operator are compared between the ERP and the legacy activity export.
  In the synthetic November, four rows were corrected in the ERP after the export was taken: the export
  is discarded and the ERP is used.

### 5. Excel-compatible rounding

Accounting audits the filing in Excel, so every amount must round like Excel's `ROUND`:

```python
>>> from payroll_automation.money import pay_for_minutes
>>> pay_for_minutes(50, Decimal("2.13"))   # 50 min x 2.13 / 60 = 1.775
Decimal('1.78')
>>> round(50 * 2.13 / 60, 2)               # Python float + banker's rounding
1.77
```

`1.775` cannot be stored exactly as a binary float (it is `1.77499999...`), and Python's `round` sends
exact halves to the even digit anyway. Money here is `Decimal`, minutes x rate is an exact `Fraction`,
and rounding is `ROUND_HALF_UP`: the half cent goes up, like Excel.

## Validations it runs every month

| # | Validation | What would have happened without it | What it does |
|---|---|---|---|
| 1 | Period of every file | Last month's register, dropped in this month's folder, declared again | Reads the printed period; discards with a reason; exit 2 if a mandatory input only exists for another period |
| 2 | Duplicated versions | The first version of a register, with a wrong bonus, used | Takes the latest "Generated" and notes it |
| 3 | Printed totals | A row lost while reading a PDF goes unnoticed | Rows must add up to the printed TOTAL to the cent |
| 4 | Stale activity export | Minutes corrected in the ERP paid but not declared | Compares minutes per operator; uses the ERP |
| 5 | Hire without affiliation | An invented or empty ISSS number sent to the portal | `000000000` and `BLOCKED`; never invented |
| 6 | Fixed-range formulas | A new hire missing from the spreadsheet's totals | Reads the formulas; warns; uses every row |
| 7 | Legacy cost centre vs area columns | A nursery supervisor still booked to administration | Warns; the columns win |
| 8 | Legacy percentages vs register columns | Contributions and salaries split differently without anyone deciding | "Decision needed" in the guide |
| 9 | Independent verification | A bug in the rules goes straight to the portal | A second, vectorised implementation in integer cents recomputes every line |
| 10 | Portal reconciliation and entry balance | A difference accepted by the portal breaks next month's base | Person-by-person reconciliation; every entry balances and matches its source |

Details: [docs/validations.md](docs/validations.md). Business rules: [docs/business-rules.md](docs/business-rules.md).

## Real-world results

From the first month in production, as presented to management (no amounts):

![People's time per monthly close](docs/img/time_saved.png)

- **Before:** 8–10 h a month of manual work (96–120 h a year), with data from about 10 files in 5 folders and the knowledge in a single person.
- **After:** ~1.5–2 h a month of people's work (**estimate**, to be measured at the next close), i.e. 6–8.5 h less a month (72–102 h a year). Breakdown: ~15 min to answer the changes, ~30 min to upload to the portal, ~15 min to review allocation and entries, ~30–45 min to record them in SAP.
- **First month in production:** about 50 people in 4 groups; 0 differences between the generated file and what the portal accepted; allocation balanced to the cent; 8 journal entries ready with single-area distribution rules.
- **6 findings before reaching the ERP:** 5 resolved and 1 pending a management decision.
- The previous month was reproduced **byte for byte** as a regression test.
- The fixed percentage was **more than 10 points** away from real hours in at least one pay period.

## Human-in-the-loop and the AI agent

In production the close is run by **Claude** with a written procedure (a *skill*, sanitized in
[`agent/SKILL.md`](agent/SKILL.md)) and a **read-only connector** to SAP Business One that exposes one
tool, `operator_hours_report(date_from, date_to, group_by)`. See [`agent/README.md`](agent/README.md)
for the sequence diagram.

| Claude does | People do | Why |
|---|---|---|
| Reads the inbox, picks and validates files | Answer only what is in no file: affiliation of hires, confirmation of terminations and subsidies | Legal facts about people need a person's word |
| Reads minutes from the ERP (read only) | Upload the file to the SPU portal | The filing is a legal declaration |
| Builds the file, the book, the allocation and the entries; runs every check | Review and record the entries in the ERP | Posting is an accounting responsibility |
| Writes the monthly guide and says what is pending | Decide open questions (e.g. which split source to use) | Policy decisions are management's |

Hard rules for the agent: never write to the ERP, never upload to the portal, never invent data, never
overwrite the user's files without asking, and run the regression tests before changing a script.

## Quickstart

Requires Python 3.13.

**Windows (PowerShell)**

```powershell
git clone https://github.com/Edugar97/hours-based-payroll-automation.git
cd hours-based-payroll-automation
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
python -m playwright install chromium
payroll demo
```

**Linux / macOS**

```bash
git clone https://github.com/Edugar97/hours-based-payroll-automation.git
cd hours-based-payroll-automation
python3.13 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
python -m playwright install chromium
payroll demo
```

`payroll demo` closes October (as-of 2026-11-03) and then November (as-of 2026-12-10) end to end
with the demo answers and writes everything to `output/` in a few seconds. Other commands:
`payroll --help` (`generate-data`, `extract-activities`, `discover`, `changes`, `build-filing`,
`simulate-portal`, `allocate`, `journal-entries`, `guide`, `demo`). Exit codes: `0` OK, `2` stop for
human review, `1` unexpected error.

## Sample outputs

November 2026 (synthetic), in [`docs/sample-output/`](docs/sample-output/):

- [`112026.csv`](docs/sample-output/112026.csv): the SPU upload file (21 columns)
- [`book_112026.xlsx`](docs/sample-output/book_112026.xlsx): the book with Excel formulas
- [`allocation_112026.xlsx`](docs/sample-output/allocation_112026.xlsx): weights, bases, contributions entry, reconciliation
- [`journal_entries_112026.xlsx`](docs/sample-output/journal_entries_112026.xlsx): 8 payroll entries + fixed-vs-hours sheet
- [`review_112026.json`](docs/sample-output/review_112026.json): files chosen and discarded, warnings, proposals
- [`guide_112026.pdf`](docs/sample-output/guide_112026.pdf): the monthly guide

<a href="docs/sample-output/guide_112026.pdf"><img src="docs/img/guide_page1.png" alt="First page of the November guide" width="480"></a>

A walkthrough of the hours engine, executed with its outputs: [`notebooks/hours_engine_walkthrough.ipynb`](notebooks/hours_engine_walkthrough.ipynb).

## Repository structure

```
├── config/params.yaml            all rates and parameters (editable)
├── src/payroll_automation/
│   ├── money.py · hours.py       Excel-compatible money; the hours engine
│   ├── erp/                      activity extract, legacy-export check, HANA SQL template
│   ├── ingest/                   discovery and the PDF / Excel register readers
│   ├── filing/                   SPU rules, changes, CSV + validator, book, independent check
│   ├── allocation/               ISSS / AFP / INCAF allocation and reconciliation
│   ├── journal/                  payroll journal entries, fixed-vs-hours comparison
│   ├── reporting/                monthly guide (Jinja2 + Playwright) and charts
│   ├── portal_sim.py · pipeline.py · cli.py
├── data/synthetic/               the generated monthly inboxes (September–December 2026)
├── scripts/                      synthetic data generator, leak scan
├── agent/                        sanitized skill, production setup, mock connector response
├── notebooks/                    hours-engine walkthrough
├── docs/                         business rules, SPU format, validations, decisions, references
└── tests/                        unit, validations, golden (byte-exact CSV), property-based
```

## Testing & CI

```bash
pytest                 # 100 tests: unit, one per validation and scenario, property-based, golden
pytest -m "not pdf"    # what CI runs (no Chromium needed)
ruff check .
```

- **Golden files:** the October and November SPU files must come out byte for byte as approved
  (`tests/golden/`). They change only with an approved rule, recorded in
  [docs/decisions.md](docs/decisions.md).
- **Property-based (Hypothesis):** allocations always add up exactly; the rounding difference is
  under 1.00 and lands on the largest base; every journal entry balances.
- **Determinism:** the generator, run twice with seed 42, produces identical CSV/JSON/PDF bytes and
  identical .xlsx cell contents, equal to the committed data.
- **CI:** GitHub Actions on every push and pull request (Ubuntu, Python 3.13, ruff + pytest).

## Data & privacy

- Clean-room: written from a specification, without access to the production code or data.
- All data is synthetic and reproducible (`payroll generate-data --seed 42`); every identifier
  starts with `99`; the company in the documents is "AgroDemo, S.A. de C.V. (fictitious)".
- Account codes and distribution rules are fictitious.
- Statutory rates are parameters with public sources in [docs/references.md](docs/references.md);
  verify them before any real use.
- `scripts/leak_scan.py` checks every versioned file, PDF text and metadata, spreadsheet cells and
  properties, and every commit for e-mails, phone numbers, real-looking IDs, local paths, private hosts
  and a private denylist, and must report 0 findings before every push.

## Tech stack

Python 3.13 · pandas · openpyxl · `decimal` / `fractions` · pdfplumber · reportlab · Jinja2 ·
Playwright (Chromium) · matplotlib · Typer · pytest · Hypothesis · ruff · GitHub Actions ·
SAP Business One on HANA (SQLScript) · Claude + MCP (read-only connector)

## Roadmap

- Load the journal entries into SAP Business One automatically with DTW templates or the Service Layer
  (still with a person approving).
- Measure people's real time at the next monthly close and replace the estimate.

## Author

**Raúl Eduardo García Cuéllar**: IT lead and SAP Business One (HANA) administrator, data analyst.

[![LinkedIn](https://img.shields.io/badge/LinkedIn-0A66C2?style=flat&logo=linkedin&logoColor=white)](https://www.linkedin.com/in/raúl-eduardo-garcía-cuéllar-5843bb40a/)
[![GitHub](https://img.shields.io/badge/GitHub-Edugar97-181717?style=flat&logo=github&logoColor=white)](https://github.com/Edugar97)
