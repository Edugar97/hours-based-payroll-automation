import shutil

import pdfplumber
import pytest

from payroll_automation.config import DEFAULT_DATA, Context, Month, Params
from payroll_automation.reporting.guide import build_guide


def _chromium_available() -> bool:
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            p.chromium.launch().close()
        return True
    except Exception:  # noqa: BLE001
        return False


@pytest.mark.pdf
def test_monthly_guide_pdf(demo_out, tmp_path):
    if not _chromium_available():
        pytest.skip("Chromium not installed (python -m playwright install chromium)")
    out = tmp_path / "out"
    shutil.copytree(demo_out, out)
    g = build_guide(Context(Month(2026, 11), Params.load(), data_dir=DEFAULT_DATA, out_root=out))
    assert g.exit_code == 0 and g.pdf.exists()
    with pdfplumber.open(g.pdf) as pdf:
        text = "\n".join(p.extract_text() or "" for p in pdf.pages)
        assert pdf.pages[0].width < pdf.pages[0].height  # A4 portrait
        fonts = {c["fontname"] for p in pdf.pages for c in p.chars}
    for heading in ("Summary", "Input files", "Changes", "Controls", "Allocation", "Payroll journal entries",
                    "Warnings", "Decisions needed", "Uploaded to the portal"):
        assert heading in text
    assert any("IBMPlexSans" in f for f in fonts)
