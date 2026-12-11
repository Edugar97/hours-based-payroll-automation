"""Leak scan: run before every push. Exit code 1 (with file and line) on any finding.

Scans every versioned file (``git ls-files``): text files line by line, the text and metadata of
PDFs, the cells and properties (creator, lastModifiedBy) of .xlsx files, plus every commit message
and author/committer e-mail. It looks for:

* e-mail addresses (except GitHub noreply addresses, other ``noreply@`` addresses used in commit
  trailers, and ``@example.com``), phone numbers, 9- or 14-digit numbers that do not start with 99,
  Windows paths with a drive letter or a user folder, and private hosts;
* every term of ``.local/denylist.txt`` (one per line, case-insensitive). That file lives only on
  the author's machine and is ignored by git.
"""

from __future__ import annotations

import re
import subprocess
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DENYLIST = ROOT / ".local" / "denylist.txt"

TEXT_SUFFIXES = {".py", ".md", ".txt", ".toml", ".yaml", ".yml", ".json", ".csv", ".sql", ".ipynb", ".j2", ".html",
                 ".cfg", ".ini", ""}
SKIP = {"assets/fonts/OFL.txt"}  # third-party license text, checked once by hand

RE_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
ALLOWED_EMAIL = re.compile(r"(@users\.noreply\.github\.com$|^noreply@|@example\.com$)", re.I)
RE_PHONE = re.compile(r"(?:\+503[\s-]?)\d{4}[\s-]?\d{4}|\b[267]\d{3}-\d{4}\b")
RE_LONG_NUMBER = re.compile(r"(?<![\w.])(\d{14}|\d{9})(?![\w.])")
# Pieces are concatenated so that this file does not match its own patterns.
RE_WIN_PATH = re.compile(r"\b[A-Za-z]:\\[^\s\"']+|\\" + "Users" + r"\\|/c/" + "Users/|My" + r"\s" + "Drive", re.I)
RE_PDF_DATE = re.compile("D" + r":\d{14}")  # PDF dates (D:YYYYMMDDHHmmSS)
RE_PRIVATE_HOST = re.compile(r"\b(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}\b|"
                             r"\b[\w-]+\.(?:local|lan|internal|corp)\b", re.I)


def fold(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()


def load_denylist() -> list[str]:
    if not DENYLIST.exists():
        print(f"warning: {DENYLIST.relative_to(ROOT)} not found; denylist terms not checked", file=sys.stderr)
        return []
    return [t.strip() for t in DENYLIST.read_text(encoding="utf-8").splitlines() if t.strip()]


def scan_text(where: str, text: str, deny: list[str]) -> list[str]:
    findings = []
    folded_deny = [fold(t) for t in deny]
    for n, line in enumerate(text.splitlines(), start=1):
        loc = f"{where}:{n}"
        for m in RE_EMAIL.finditer(line):
            if not ALLOWED_EMAIL.search(m.group(0)):
                findings.append(f"{loc}: e-mail address {m.group(0)}")
        for m in RE_PHONE.finditer(line):
            findings.append(f"{loc}: phone number {m.group(0)}")
        for m in RE_LONG_NUMBER.finditer(line):
            if not m.group(1).startswith("99") and m.group(1) != "000000000":
                findings.append(f"{loc}: {len(m.group(1))}-digit number {m.group(1)} not starting with 99")
        for m in RE_WIN_PATH.finditer(line):
            findings.append(f"{loc}: Windows path {m.group(0)[:60]}")
        for m in RE_PRIVATE_HOST.finditer(line):
            findings.append(f"{loc}: private host {m.group(0)}")
        low = fold(line)
        for term, folded in zip(deny, folded_deny, strict=True):
            if folded and folded in low:
                findings.append(f"{loc}: denylisted term {term!r}")
    return findings


def scan_pdf(path: Path, rel: str, deny: list[str]) -> list[str]:
    import pdfplumber

    with pdfplumber.open(path) as pdf:
        meta = "\n".join(f"{k}: {RE_PDF_DATE.sub('D:<date>', str(v))}" for k, v in (pdf.metadata or {}).items())
        text = "\n".join(p.extract_text() or "" for p in pdf.pages)
    return scan_text(f"{rel} [metadata]", meta, deny) + scan_text(f"{rel} [text]", text, deny)


def scan_xlsx(path: Path, rel: str, deny: list[str]) -> list[str]:
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True)
    props = wb.properties
    meta = "\n".join(f"{k}: {getattr(props, k) or ''}" for k in ("creator", "lastModifiedBy", "title", "subject",
                                                                  "description", "keywords", "company"
                                                                  if hasattr(props, "company") else "title"))
    findings = scan_text(f"{rel} [properties]", meta, deny)
    for ws in wb.worksheets:
        lines = []
        for row in ws.iter_rows(values_only=True):
            lines.append("\t".join("" if v is None else (repr(v) if isinstance(v, float) else str(v)) for v in row))
        findings += scan_text(f"{rel} [{ws.title}]", "\n".join(lines), deny)
    wb.close()
    return findings


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                          check=True).stdout


def main() -> int:
    deny = load_denylist()
    findings: list[str] = []
    files = [f for f in git("ls-files", "-z").split("\0") if f]
    for rel in files:
        if rel in SKIP:
            continue
        path = ROOT / rel
        if not path.exists():
            continue
        suffix = path.suffix.lower()
        findings += scan_text(f"{rel} [name]", rel, deny)
        if suffix == ".pdf":
            findings += scan_pdf(path, rel, deny)
        elif suffix == ".xlsx":
            findings += scan_xlsx(path, rel, deny)
        elif suffix in TEXT_SUFFIXES:
            findings += scan_text(rel, path.read_text(encoding="utf-8", errors="replace"), deny)
    log = git("log", "--all", "--format=%H%x1f%an <%ae>%x1f%cn <%ce>%x1f%B%x1e")
    for entry in filter(None, (e.strip() for e in log.split("\x1e"))):
        sha, author, committer, body = (entry.split("\x1f") + ["", "", ""])[:4]
        findings += scan_text(f"commit {sha[:8]} [author]", f"{author}\n{committer}".replace("<", " ").replace(">", " "),
                              deny)
        findings += scan_text(f"commit {sha[:8]} [message]", body, deny)
    for f in findings:
        print(f)
    print(f"leak scan: {len(files)} files and {log.count(chr(0x1e))} commits checked, {len(findings)} findings")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
