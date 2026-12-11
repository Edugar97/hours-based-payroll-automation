import importlib.util

import pytest

from payroll_automation.config import REPO_ROOT

spec = importlib.util.spec_from_file_location("leak_scan", REPO_ROOT / "scripts" / "leak_scan.py")
leak_scan = importlib.util.module_from_spec(spec)
spec.loader.exec_module(leak_scan)


@pytest.mark.parametrize("line", [
    "contact: someone@contoso.com", "tel +503 2222-3333", "nit 06141234567890", "isss 123456789",
    "C:" + "\\" + "Users" + "\\" + "someone", "host 192.168.1.20", "server intranet.local",
])
def test_generic_patterns_are_caught(line):
    assert leak_scan.scan_text("t", line, [])


@pytest.mark.parametrize("line", [
    "991234567 99999999999999 000000000", "1+someone@users.noreply.github.com", "noreply@anthropic.com",
    "dev@example.com", "2026-11-30 total 7571.20",
])
def test_allowed_values_pass(line):
    assert leak_scan.scan_text("t", line, []) == []


def test_denylist_is_case_and_accent_insensitive():
    assert leak_scan.scan_text("t", "ACME Agrícola", ["acme agricola"])
