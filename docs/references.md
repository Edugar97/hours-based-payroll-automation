# References

Checked accessible on 2026-12-10.

| Topic | Source |
|---|---|
| SPU upload file structure (fields, lengths, observation-code catalog, document and institution catalogs, 25-character file name) | Superintendencia del Sistema Financiero, *Estructura del archivo de carga*: <https://ssf.gob.sv/wp-content/uploads/2023/05/ESTRUCTURA-DEL-ARCHIVO-DE-CARGA.pdf> |
| ISSS rates (employee 3 %, employer 7.5 %, on a base up to USD 1,000) and AFP rates (employee 7.25 %, employer 8.75 %, on the full salary) | PwC Worldwide Tax Summaries, *El Salvador – Individual – Other taxes*: <https://taxsummaries.pwc.com/el-salvador/individual/other-taxes> |
| IBM Plex fonts (SIL Open Font License 1.1) | <https://github.com/IBM/plex> — license in `assets/fonts/OFL.txt` |

Notes:

* The PwC page does not cover the training levy. The INCAF rate in `params.yaml` (1 % employer
  contribution collected with ISSS, capped like ISSS) is the parameter used by this project;
  verify it against current law before any real use.
* Rates are parameters: nothing in the code hard-codes them.
