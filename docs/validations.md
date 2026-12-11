# Validations

Each validation has a test in [`tests/validations/`](../tests/validations/). Exit code 2 means
"stop for human review"; the reason is written in `review_MMYYYY.json` or printed by the command.

| # | Validation | What it does | Without it | Test |
|---|---|---|---|---|
| 1 | Period of every file | Reads the printed period. Monthly registers: 1st to last day of the month. Field-crew periods: cut-off in the month for the SPU, pending ones for journal entries. Anything else is discarded with its reason; if a mandatory input only exists for another period, exit 2 naming the file to replace. | October's laboratory register, copied into November's folder, would be declared again. | `test_period.py` |
| 2 | Duplicated versions | Takes the latest "Generated" (then the file date) and notes which one. | The first version of the field-crew register to 05/11, with a wrong bonus, could be used. | `test_duplicates.py` |
| 3 | Printed totals | Rows read must add up to the printed TOTAL to the cent; otherwise exit 2. | A row lost while reading a PDF would go unnoticed. | `test_printed_totals.py` |
| 4 | Stale activity export | Compares minutes per operator between the ERP and the legacy export; if they differ, the export is discarded, the ERP is used, and `extract-activities --validate` exits 2. | Minutes corrected in the ERP after the export would be paid but not declared. | `test_stale_export.py` |
| 5 | Hire without affiliation | `000000000` and `BLOCKED`; never invented. | An invented or empty ISSS number would be rejected by the portal, or worse, accepted for the wrong person. | `test_missing_affiliation.py` |
| 6 | Fixed-range formulas in the admin register | Reads formulas (openpyxl without `data_only`). If the TOTAL block does not cover every row, warns; downstream steps use every row. | The new hire's salary would be missing from any total taken from the block. | `test_fixed_range.py` |
| 7 | Legacy cost centre vs area columns | Warns; the columns win. | A nursery supervisor would keep being booked to administration. | `test_cost_center.py` |
| 8 | Legacy percentages vs admin columns | "Decision needed" in the guide; `admin_split_source` is applied. | Contributions and salaries of the same person would be split differently without anyone deciding it. | `test_legacy_percentages.py` |
| 9 | Independent verification | `verify.py` recomputes every CSV line with a second, vectorised pandas implementation in integer cents (no `rules.py`) and compares to the cent; any difference is `REVIEW`, exit 2. With LibreOffice, the book's formulas are also recalculated and compared; without it, that is noted. | A bug in the rules would go straight to the portal. | `test_independent_check.py` |
| 10 | Portal reconciliation and entry balance | Portal detail vs CSV per person; every entry balances and equals its register or the detail. | A difference accepted by the portal would silently break next month's base. | `test_reconciliation.py` |

## Scenario coverage

The synthetic data plants twelve scenarios (see [data-dictionary.md](data-dictionary.md)). Each one
has a test in `tests/validations/test_scenarios.py` or in the files above.
