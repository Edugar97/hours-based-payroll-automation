# Decisions

Choices made where the specification left room, and every approved rule change that moves the
golden files. Newest last.

| # | Decision | Why |
|---|---|---|
| 1 | Field-crew `vacation_premium` column is the statutory 30 % premium and is added as printed. | The register already prints the premium, not the vacation pay; adding 30 % again would double it. |
| 2 | Administrative additional pay = `bonus + commission`. | Both are variable pay on top of the nominal salary in the area columns. |
| 3 | The SPU file uses CRLF line endings and no BOM (`csv_bom: false`). | Same bytes as a CSV saved from Excel on Windows; `.gitattributes` keeps them (`*.csv -text`) so golden files match on Linux. |
| 4 | Lines are ordered by group (laboratory, greenhouse & nursery, field crew, administrative, security), then employee ID. | Stable order makes the golden comparison byte-exact. |
| 5 | Excel registers have no printed totals: the "printed" TOTAL is what the SUM formula would display. Validation 3 is enforced on PDFs; on Excel, a TOTAL range that leaves rows out is validation 6 (warning). | openpyxl writes formulas without cached values; the amounts always come from every row. |
| 6 | Unanswered subsidy proposals are declared as continuing, with a pending note; unanswered terminations are not applied. | Neither choice invents data; both are reported in the guide. |
| 7 | A hire answer with an invalid ISSS number (not 9 digits) or institution (not COF/MAX) is treated as missing: `000000000`, `BLOCKED`. | Never invent or pass through malformed identifiers. |
| 8 | Income tax in the synthetic registers uses a simplified, fictitious table. | The process only reads the withheld amount; the table is irrelevant to the rules. |
| 9 | The transport line of the field-crew register is not declared but is included in its journal entry, split with the register's hours (no warning). | It is a labour cost of the period, not a person. |
| 10 | The "SKIPPED" state is shown in the guide when LibreOffice is not installed. | The independent pandas check still runs; an absent tool is not an OK. |
| 11 | The admin register's `SAL` commission line counts in the entry's "by area" totals. | Commissions are booked with rule `SAL`. |
| 12 | Golden files `tests/golden/102026.csv` and `112026.csv` generated after the independent verification reported 0 differences for both months. | Section 8 of the specification. |
