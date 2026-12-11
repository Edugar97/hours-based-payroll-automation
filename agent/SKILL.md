---
name: monthly-payroll-close
description: Monthly payroll close for an agro-industrial company in El Salvador. Builds the ISSS/AFP filing for the Single Payroll System (SPU), allocates ISSS, AFP and INCAF by area with real hours, prepares the SAP Business One payroll journal entries and writes the monthly guide. Use it for any of those parts.
---

# Monthly payroll close (sanitized procedure)

This is the procedure an AI agent (Claude) follows in production, with paths and identifiers made
generic. The scripts it runs are the `payroll` commands of this repository.

## Ground rules

1. **The ERP is read only, through the read-only connector.** Activity minutes come from the MCP
   tool `operator_hours_report(date_from, date_to, group_by)`. Never write to the ERP.
2. **Never upload to the SPU portal and never post journal entries.** A person uploads the file and
   records the entries; the agent prepares and checks them.
3. **Ask only what is in no file:** the ISSS number and pension institution of hires, and the
   confirmation of probable terminations and ISSS subsidies. Everything else comes from the files.
4. **Never invent data.** A missing affiliation goes out as `000000000`, the filing is `BLOCKED`, and
   the person is told what is missing.
5. **Do not overwrite the user's files without asking.** Outputs go to the month's output folder.
6. **Before changing a script, the regression tests pass** (`pytest`), including last month's file
   reproduced byte for byte.
7. Exit code 2 means "stop and show the person why"; never work around it.

## Inputs

| Input | Where |
|---|---|
| Monthly registers (laboratory, greenhouse & nursery) | `<HR_ROOT>/<YYYY>/<MM>/` (PDF) |
| Field-crew registers (14-day periods) | `<HR_ROOT>/<YYYY>/<MM>/`, sometimes the next month's folder (PDF) |
| Administrative and security registers | `<HR_ROOT>/<YYYY>/<MM>/` (Excel) |
| Contracts, legacy split percentages | `<HR_ROOT>/shared/` |
| Last month's book, uploaded CSV and journal summary | `<PAYROLL_OUT>/<YYYY-MM-prev>/` |
| Activity minutes | read-only connector, `operator_hours_report` |

## Part 1 · Filing

1. `payroll discover --month <YYYY-MM> --as-of <date>`. Read `review_MMYYYY.json`. If the exit code
   is 2, tell the person which file to replace and stop.
2. Call `operator_hours_report(date_from=<first day>, date_to=<last day>, group_by="detail")` and save
   the response as `erp_extract_MMYYYY.json` in the month's inbox.
3. `payroll extract-activities --month <YYYY-MM> --validate`. If the legacy export differs, say so:
   the ERP minutes are the ones used.
4. `payroll changes --month <YYYY-MM>`. Show the proposals (`changes_proposed.xlsx`) in a short list and
   ask only for: affiliation of hires, confirmation and date of terminations, subsidy status.
   Save the answers as `changes_confirmed_input.json`.
5. `payroll build-filing --month <YYYY-MM>`. Status must be `OK`. If `BLOCKED`, list the missing data;
   if `REVIEW`, show the independent-check differences. Do not edit the CSV by hand.
6. Hand the person `MMYYYY.csv` to upload to the portal.

## Part 2 · Allocation (when the portal detail is available)

1. The person downloads the per-person detail from the portal into the month's folder.
2. `payroll allocate --month <YYYY-MM> --detail <file>`. Report the reconciliation: if the portal and
   the CSV differ, what was uploaded wins, and the changes and the book must be updated because the
   book is next month's base.
3. If there are "decision needed" items (legacy percentages vs register columns), present them; do
   not change `admin_split_source` without the person's decision.

## Part 3 · Journal entries

1. `payroll journal-entries --month <YYYY-MM> --as-of <date>`: one entry per register, single-area
   distribution rules, field-crew periods not yet booked.
2. Check that every entry balances and matches its register; present the fixed-vs-hours comparison.
3. The person records the entries in the ERP.

## Part 4 · Monthly guide

1. `payroll guide --month <YYYY-MM> [--uploaded "<text>"]`.
2. Open the PDF and look at every page before handing it over.

## Reporting back

Answer in short lines: status, lines declared, totals, what is pending and who has to do it.
Mention every warning the commands print.
