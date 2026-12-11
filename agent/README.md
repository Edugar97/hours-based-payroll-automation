# How it runs in production

In production the monthly close is run by **Claude** with three pieces:

1. **A skill** (`SKILL.md`, sanitized here): the written procedure, with the rules the agent must
   not break.
2. **A read-only connector (MCP server) to SAP Business One**: the agent reads activity minutes with
   the tool `operator_hours_report(date_from, date_to, group_by)` and nothing else. The SAP user behind
   the connector cannot post documents.
3. **The scripts** (the `payroll` commands in this repository).

People keep the steps that carry legal or accounting responsibility: answering the changes of the
month, uploading the file to the SPU portal and recording the journal entries in the ERP.

```mermaid
sequenceDiagram
    autonumber
    actor HR as HR / payroll
    participant C as Claude (skill)
    participant MCP as SAP B1 connector (read only)
    participant S as payroll scripts
    participant P as SPU portal
    participant ERP as SAP Business One

    HR->>C: "Close November"
    C->>S: payroll discover
    S-->>C: files chosen / discarded, warnings
    C->>MCP: operator_hours_report(2026-11-01, 2026-11-30, detail)
    MCP-->>C: activity rows with exact minutes
    C->>S: extract-activities --validate, changes
    S-->>C: proposals (hires, terminations, subsidies)
    C->>HR: only what is in no file: affiliation, confirmations
    HR-->>C: answers
    C->>S: build-filing (validator + independent check)
    S-->>C: MMYYYY.csv, book, status OK
    C->>HR: file ready to upload
    HR->>P: upload MMYYYY.csv
    P-->>HR: per-person contribution detail
    HR->>C: detail downloaded
    C->>S: allocate, journal-entries, guide
    S-->>C: allocation entry, 8 payroll entries, guide PDF
    C->>HR: entries to record + guide
    HR->>ERP: record journal entries
```

`mock_erp_response.json` shows the shape of the connector's answer; the full synthetic responses
are in `data/synthetic/<month>/inbox/erp_extract_MMYYYY.json`.

The SQL that produces these minutes from standard SAP Business One tables (activities, employees,
activity types and subjects) is a template in
[`src/payroll_automation/erp/sql/activity_minutes_sap_b1_hana.sql`](../src/payroll_automation/erp/sql/activity_minutes_sap_b1_hana.sql).
