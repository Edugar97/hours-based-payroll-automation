"""Shared fixtures: one full demo run (October then November) per test session, and helpers to
run months on a mutated copy of the synthetic data."""

from __future__ import annotations

import datetime as dt
import importlib.util
import shutil
import sys
from pathlib import Path

import pytest

from payroll_automation.config import DEFAULT_DATA, REPO_ROOT, Context, Month, Params
from payroll_automation.pipeline import demo_months, run_month

OCT, NOV = Month(2026, 10), Month(2026, 11)
AS_OF = {OCT: dt.date(2026, 11, 3), NOV: dt.date(2026, 12, 10)}


def make_ctx(month: Month, data: Path, out: Path, answers: bool = True, params: Params | None = None) -> Context:
    ans = data / month.iso / f"demo_answers_{month.mmyyyy}.json" if answers else None
    return Context(month, params or Params.load(), data_dir=data, out_root=out, as_of=AS_OF[month], answers=ans)


@pytest.fixture(scope="session")
def demo_out(tmp_path_factory) -> Path:
    """output/ of a full demo run on the committed synthetic data (no guide PDF)."""
    out = tmp_path_factory.mktemp("demo_output")
    for month, as_of in demo_months():
        ctx = Context(month, Params.load(), data_dir=DEFAULT_DATA, out_root=out, as_of=as_of,
                      answers=DEFAULT_DATA / month.iso / f"demo_answers_{month.mmyyyy}.json")
        result = run_month(ctx, guide=False)
        assert result.exit_code == 0, result.messages
    return out


@pytest.fixture()
def data_copy(tmp_path) -> Path:
    """A writable copy of data/synthetic for tests that plant a problem."""
    dest = tmp_path / "synthetic"
    shutil.copytree(DEFAULT_DATA, dest)
    return dest


@pytest.fixture()
def october_done(data_copy, tmp_path) -> tuple[Path, Path]:
    """A data copy plus an output root where October has already been closed."""
    out = tmp_path / "out"
    assert run_month(make_ctx(OCT, data_copy, out), guide=False).exit_code == 0
    return data_copy, out


def load_generator():
    spec = importlib.util.spec_from_file_location("generate_synthetic_data",
                                                  REPO_ROOT / "scripts" / "generate_synthetic_data.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["generate_synthetic_data"] = module
    spec.loader.exec_module(module)
    return module
