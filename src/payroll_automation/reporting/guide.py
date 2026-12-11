"""Monthly guide: HTML (Jinja2) -> A4 PDF (Playwright + Chromium) with IBM Plex embedded.

Built only from the JSON summaries of the month. Without Chromium the HTML is kept and the exit
code is 2.
"""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from ..config import AREAS, REPO_ROOT, Context, Month
from ..filing.rules import CODES, GROUP_LABEL
from ..reporting.charts import AREA_COLORS, AREA_NAMES

TEMPLATES = Path(__file__).parent / "templates"
FONTS = REPO_ROOT / "assets" / "fonts"


@dataclass
class GuideResult:
    html: Path
    pdf: Path | None
    exit_code: int
    message: str


def _font_css() -> str:
    faces = [("IBM Plex Sans", "IBMPlexSans-Regular.ttf", 400), ("IBM Plex Sans", "IBMPlexSans-SemiBold.ttf", 600),
             ("IBM Plex Sans", "IBMPlexSans-Bold.ttf", 700), ("IBM Plex Mono", "IBMPlexMono-Regular.ttf", 400)]
    css = []
    for family, file, weight in faces:
        path = FONTS / file
        if path.exists():
            data = base64.b64encode(path.read_bytes()).decode("ascii")
            css.append(f"@font-face{{font-family:'{family}';font-weight:{weight};"
                       f"src:url(data:font/ttf;base64,{data}) format('truetype');}}")
    return "\n".join(css)


def _load(path: Path) -> dict:
    if not path.exists():
        return {}
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def money(value) -> str:
    try:
        return f"{Decimal(str(value)):,.2f}"
    except Exception:  # noqa: BLE001
        return str(value)


def _env() -> Environment:
    env = Environment(loader=FileSystemLoader(TEMPLATES), autoescape=select_autoescape(["html"]))
    env.filters["money"] = money
    return env


def render_pdf(html: str, html_path: Path, pdf_path: Path) -> tuple[Path | None, str]:
    html_path.write_text(html, encoding="utf-8")
    try:
        from playwright.sync_api import Error as PWError
        from playwright.sync_api import sync_playwright
    except ImportError:
        return None, "Playwright is not installed: HTML kept"
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page()
            page.set_content(html, wait_until="load")
            page.pdf(path=str(pdf_path), format="A4", print_background=True, display_header_footer=True,
                     header_template="<span></span>",
                     footer_template="<div style='font-size:7px;color:#888;width:100%;text-align:center;"
                                     "font-family:sans-serif'><span class='pageNumber'></span> / "
                                     "<span class='totalPages'></span></div>",
                     margin={"top": "14mm", "bottom": "14mm", "left": "14mm", "right": "14mm"})
            browser.close()
    except PWError as exc:
        return None, f"Chromium not available ({str(exc).splitlines()[0]}); HTML kept. " \
                     f"Run: python -m playwright install chromium"
    return pdf_path, "ok"


def guide_context(ctx: Context, uploaded: str = "") -> dict:
    m = ctx.month
    review = _load(ctx.out_file("review", "json"))
    filing = _load(ctx.out_file("filing_summary", "json"))
    alloc = _load(ctx.out_file("allocation_summary", "json"))
    journal = _load(ctx.out_file("journal_summary", "json"))
    statuses = [filing.get("status"), alloc.get("status"), journal.get("status")]
    status = "BLOCKED" if "BLOCKED" in statuses else ("REVIEW" if "REVIEW" in statuses or None in statuses else "OK")
    areas_used = [a for a in AREAS if any(a in alloc.get("amounts", {}).get(c, {}) for c in alloc.get("amounts", {}))]
    alloc_rows = []
    for a in areas_used:
        row = {"area": a, "name": AREA_NAMES[a]}
        for c in ("ISSS", "INCAF", "AFP_COF", "AFP_MAX"):
            row[c] = alloc.get("amounts", {}).get(c, {}).get(a, "0")
        row["total"] = str(sum(Decimal(row[c]) for c in ("ISSS", "INCAF", "AFP_COF", "AFP_MAX")))
        alloc_rows.append(row)
    controls = [
        ("SPU file validator", not filing.get("validator_errors"),
         f"{len(filing.get('validator_errors', []))} errors" if filing.get("validator_errors") else "21 columns, formats and codes OK"),
        ("Independent recomputation (pandas, cents)", not filing.get("verification_differences"),
         f"{len(filing.get('verification_differences', []))} differences" if filing.get("verification_differences") else "0 differences"),
        ("Excel formulas recalculated (LibreOffice)",
         None if filing.get("libreoffice", {}).get("status") == "skipped"
         else filing.get("libreoffice", {}).get("status") != "differences",
         "; ".join(filing.get("libreoffice", {}).get("notes", [])) or filing.get("libreoffice", {}).get("status", "")),
        ("Portal detail vs generated CSV", not alloc.get("reconciliation"),
         f"{len(alloc.get('reconciliation', []))} differences" if alloc.get("reconciliation") else "0 differences"),
        ("Contributions entry balances and matches the detail",
         alloc.get("entry", {}).get("balanced") and alloc.get("entry_matches_detail"),
         f"debit {money(alloc.get('entry', {}).get('debit', 0))} = credit {money(alloc.get('entry', {}).get('credit', 0))}"),
        ("Payroll entries balance and match their registers", journal.get("status") == "OK",
         f"{journal.get('count', 0)} entries" + (f"; {'; '.join(journal.get('problems', []))}" if journal.get("problems") else "")),
        ("Rows add up to every printed TOTAL", not any("printed TOTAL" in e for e in review.get("errors", [])), "PDF registers"),
    ]
    warnings = review.get("warnings", []) + filing.get("warnings", []) + journal.get("warnings", []) + \
        alloc.get("weight_notes", []) + filing.get("notes", [])
    return {
        "company": ctx.params.company_name, "month": m, "month_label": f"{m.name.title()} {m.year}",
        "status": status, "review": review, "filing": filing, "alloc": alloc, "journal": journal,
        "alloc_rows": alloc_rows, "controls": controls, "warnings": warnings,
        "decisions": review.get("decisions", []), "pending": filing.get("pending", []),
        "uploaded": uploaded, "group_label": GROUP_LABEL, "codes": CODES, "area_colors": AREA_COLORS,
        "area_names": AREA_NAMES, "font_css": _font_css(), "areas": AREAS,
    }


def build_guide(ctx: Context, uploaded: str = "") -> GuideResult:
    html = _env().get_template("guide.html.j2").render(**guide_context(ctx, uploaded))
    html_path, pdf_path = ctx.out_file("guide", "html"), ctx.out_file("guide", "pdf")
    pdf, msg = render_pdf(html, html_path, pdf_path)
    if pdf is None:
        return GuideResult(html_path, None, 2, f"guide: {msg}")
    return GuideResult(html_path, pdf, 0, f"guide written: {pdf.name}")


def build_general_guide(out_dir: Path, params) -> GuideResult:
    out_dir.mkdir(parents=True, exist_ok=True)
    html = _env().get_template("general.html.j2").render(company=params.company_name, font_css=_font_css(),
                                                         codes=CODES, group_label=GROUP_LABEL, month=Month(2026, 11))
    pdf, msg = render_pdf(html, out_dir / "process_guide.html", out_dir / "process_guide.pdf")
    if pdf is None:
        return GuideResult(out_dir / "process_guide.html", None, 2, f"general guide: {msg}")
    return GuideResult(out_dir / "process_guide.html", pdf, 0, f"general guide written: {pdf.name}")
