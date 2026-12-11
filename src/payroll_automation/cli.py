"""Command line: ``payroll <command>``. Exit codes: 0 OK, 2 stop for human review, 1 unexpected error."""

from __future__ import annotations

import datetime as dt
import functools
import runpy
import sys
from pathlib import Path

import typer

from . import pipeline
from .config import DEFAULT_DATA, DEFAULT_OUTPUT, DEFAULT_PARAMS, REPO_ROOT, Context, Month, Params
from .ingest.discovery import discover, review_payload, write_json

app = typer.Typer(add_completion=False, no_args_is_help=True,
                  help="Hours-based payroll automation: SPU filing, hours-based allocation and journal entries "
                       "(synthetic data). Exit codes: 0 OK, 2 stop for human review, 1 unexpected error.")

MonthOpt = typer.Option(..., "--month", "-m", help="Month to process: 2026-11, 112026 or 11/2026.")
AsOfOpt = typer.Option(None, "--as-of", help="Cut-off date for pending field-crew registers (YYYY-MM-DD).")
DataOpt = typer.Option(DEFAULT_DATA, "--data-dir", help="Root of the monthly inboxes.")
OutOpt = typer.Option(DEFAULT_OUTPUT, "--out", help="Output root (one folder per month).")
ParamsOpt = typer.Option(DEFAULT_PARAMS, "--params", help="Parameters YAML.")
AnswersOpt = typer.Option(None, "--answers", help="JSON with the person's answers to the proposed changes.")


def _ctx(month: str, as_of: str | None, data_dir: Path, out: Path, params: Path, answers: Path | None = None) -> Context:
    m = Month.parse(month)
    if answers is None:
        confirmed = out / m.iso / "changes_confirmed_input.json"
        answers = confirmed if confirmed.exists() else None
    return Context(m, Params.load(params), data_dir=data_dir, out_root=out,
                   as_of=dt.date.fromisoformat(as_of) if as_of else None, answers=answers)


def _guarded(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except typer.Exit:
            raise
        except Exception as exc:  # noqa: BLE001
            typer.echo(f"unexpected error: {type(exc).__name__}: {exc}", err=True)
            raise typer.Exit(1) from exc
    return wrapper


def _discover(ctx: Context):
    disc = discover(ctx)
    if disc.errors:
        write_json(ctx.out_file("review", "json"), review_payload(disc, ctx))
        for e in disc.errors:
            typer.echo(f"STOP: {e}", err=True)
        raise typer.Exit(2)
    return disc


@app.command("generate-data")
@_guarded
def generate_data(seed: int = typer.Option(42, help="Random seed."),
                  out: Path = typer.Option(DEFAULT_DATA, "--out", help="Where to write the synthetic inboxes.")):
    """Generate the synthetic monthly inboxes (September to December 2026)."""
    sys.argv = ["generate_synthetic_data.py", "--seed", str(seed), "--out", str(out)]
    runpy.run_path(str(REPO_ROOT / "scripts" / "generate_synthetic_data.py"), run_name="__main__")


@app.command("discover")
@_guarded
def discover_cmd(month: str = MonthOpt, as_of: str | None = AsOfOpt, data_dir: Path = DataOpt, out: Path = OutOpt,
                 params: Path = ParamsOpt):
    """Pick and validate the month's input files; write review_MMYYYY.json."""
    ctx = _ctx(month, as_of, data_dir, out, params)
    disc = discover(ctx)
    path = write_json(ctx.out_file("review", "json"), review_payload(disc, ctx))
    typer.echo(f"{len(disc.selected)} files chosen, {len(disc.discarded)} discarded, {len(disc.warnings)} warnings "
               f"-> {path.name}")
    for e in disc.errors:
        typer.echo(f"STOP: {e}", err=True)
    raise typer.Exit(disc.exit_code)


@app.command("extract-activities")
@_guarded
def extract_activities(month: str = MonthOpt, validate: bool = typer.Option(False, "--validate",
                       help="Compare minutes per operator with the legacy export; exit 2 if they differ."),
                       data_dir: Path = DataOpt, out: Path = OutOpt, params: Path = ParamsOpt):
    """Read the ERP activity extract (read-only connector response) and summarise minutes by area."""
    ctx = _ctx(month, None, data_dir, out, params)
    disc = _discover(ctx)
    act = pipeline.step_activities(ctx, disc)
    typer.echo(f"{act.rows} ERP rows, {len(act.summary.by_area)} operators -> minutes_by_area_{ctx.month.mmyyyy}.csv")
    if validate:
        for d in act.differences:
            typer.echo(f"  {d['employee_id']} {d['operator']}: ERP {d['erp_minutes']} vs export "
                       f"{d['export_minutes']} ({d['difference']:+d} min)")
        if act.differences:
            typer.echo("STOP: the legacy export is stale; the ERP minutes are the ones to use.", err=True)
            raise typer.Exit(2)
        typer.echo("legacy export matches the ERP")


@app.command("changes")
@_guarded
def changes_cmd(month: str = MonthOpt, answers: Path | None = AnswersOpt, as_of: str | None = AsOfOpt,
                data_dir: Path = DataOpt, out: Path = OutOpt, params: Path = ParamsOpt):
    """Propose hires, terminations, subsidies and adjustments (changes_proposed.xlsx); apply answers."""
    ctx = _ctx(month, as_of, data_dir, out, params, answers)
    disc = _discover(ctx)
    act = pipeline.step_activities(ctx, disc)
    ch = pipeline.step_changes(ctx, disc, act)
    for p in ch.proposals:
        typer.echo(f"  {p.type:<11} {p.employee_id} {p.name}: {p.detail}")
    for p in ch.confirmed.pending:
        typer.echo(f"  PENDING: {p}")
    typer.echo(f"{len(ch.proposals)} proposals -> changes_proposed.xlsx; confirmed -> changes_confirmed.json")
    raise typer.Exit(2 if ch.confirmed.pending else 0)


@app.command("build-filing")
@_guarded
def build_filing(month: str = MonthOpt, answers: Path | None = AnswersOpt, as_of: str | None = AsOfOpt,
                 data_dir: Path = DataOpt, out: Path = OutOpt, params: Path = ParamsOpt):
    """Build the SPU CSV and the book with formulas; validate and verify independently."""
    ctx = _ctx(month, as_of, data_dir, out, params, answers)
    disc = _discover(ctx)
    act = pipeline.step_activities(ctx, disc)
    ch = pipeline.step_changes(ctx, disc, act)
    f = pipeline.step_filing(ctx, disc, act, ch)
    typer.echo(f"{f.status}: {len(f.lines)} lines -> {f.csv_path.name}, {f.book_path.name}")
    for key in ("blocked", "validator_errors", "verification_differences"):
        for item in f.summary[key]:
            typer.echo(f"  {key}: {item}")
    raise typer.Exit(f.exit_code)


@app.command("simulate-portal")
@_guarded
def simulate_portal(month: str = MonthOpt, out: Path = OutOpt, params: Path = ParamsOpt, data_dir: Path = DataOpt):
    """Simulate the per-person contribution detail the SPU portal returns for the generated CSV."""
    ctx = _ctx(month, None, data_dir, out, params)
    path = pipeline.step_portal(ctx)
    typer.echo(f"portal detail -> {path.name}")


@app.command("allocate")
@_guarded
def allocate_cmd(month: str = MonthOpt, detail: Path | None = typer.Option(None, "--detail",
                 help="Portal detail (.xlsx); default: the simulated one."), answers: Path | None = AnswersOpt,
                 as_of: str | None = AsOfOpt, data_dir: Path = DataOpt, out: Path = OutOpt, params: Path = ParamsOpt):
    """Allocate ISSS, AFP and INCAF by area with the portal detail; reconcile with the CSV."""
    ctx = _ctx(month, as_of, data_dir, out, params, answers)
    disc = _discover(ctx)
    act = pipeline.step_activities(ctx, disc)
    ch = pipeline.step_changes(ctx, disc, act)
    f = pipeline.step_filing(ctx, disc, act, ch)
    s = pipeline.step_allocate(ctx, disc, act, f, detail)
    typer.echo(f"{s['status']}: entry {s['entry']['debit']} = {s['entry']['credit']}, "
               f"{len(s['reconciliation'])} reconciliation differences")
    for item in s["review"] + s["reconciliation"]:
        typer.echo(f"  {item}")
    raise typer.Exit(2 if s["review"] else 0)


@app.command("journal-entries")
@_guarded
def journal_entries(month: str = MonthOpt, as_of: str | None = AsOfOpt, data_dir: Path = DataOpt, out: Path = OutOpt,
                    params: Path = ParamsOpt):
    """Build one payroll journal entry per register, plus the fixed-vs-hours comparison."""
    ctx = _ctx(month, as_of, data_dir, out, params)
    disc = _discover(ctx)
    s = pipeline.step_journal(ctx, disc)
    for e in s["entries"]:
        typer.echo(f"  {e['date']} {e['comment']:<45} {e['total']:>10} {'OK' if e['balanced'] else 'NOT BALANCED'}")
    typer.echo(f"{s['status']}: {s['count']} entries -> journal_entries_{ctx.month.mmyyyy}.xlsx")
    raise typer.Exit(0 if s["status"] == "OK" else 2)


@app.command("guide")
@_guarded
def guide_cmd(month: str | None = typer.Option(None, "--month", "-m", help="Month (required unless --general)."),
              uploaded: str = typer.Option("", "--uploaded", help="Optional 'uploaded to the portal' text."),
              general: bool = typer.Option(False, "--general", help="Write the general process guide instead."),
              data_dir: Path = DataOpt, out: Path = OutOpt, params: Path = ParamsOpt):
    """Write the monthly guide (PDF) from the month's JSON summaries."""
    from .reporting.guide import build_general_guide, build_guide

    if general:
        g = build_general_guide(out, Params.load(params))
    else:
        if not month:
            typer.echo("--month is required", err=True)
            raise typer.Exit(2)
        g = build_guide(_ctx(month, None, data_dir, out, params), uploaded)
    typer.echo(g.message)
    raise typer.Exit(g.exit_code)


@app.command("demo")
@_guarded
def demo(publish_samples: bool = typer.Option(False, "--publish-samples",
         help="Copy November's outputs to docs/sample-output/."),
         charts: bool = typer.Option(False, "--charts", help="Also redraw docs/img/ charts."),
         guide: bool = typer.Option(True, "--guide/--no-guide", help="Render the monthly guide PDFs."),
         data_dir: Path = DataOpt, out: Path = OutOpt, params: Path = ParamsOpt):
    """Run October (as-of 2026-11-03) and November (as-of 2026-12-10) end to end with the demo answers."""
    p = Params.load(params)
    code = 0
    for m, as_of in pipeline.demo_months():
        ctx = Context(m, p, data_dir=data_dir, out_root=out, as_of=as_of,
                      answers=data_dir / m.iso / f"demo_answers_{m.mmyyyy}.json")
        r = pipeline.run_month(ctx, guide=guide)
        for msg in r.messages:
            typer.echo(msg)
        code = max(code, r.exit_code)
    if publish_samples:
        copied = pipeline.publish_samples(out / "2026-11", REPO_ROOT / "docs" / "sample-output")
        typer.echo(f"{len(copied)} files copied to docs/sample-output/")
    if charts:
        from .reporting.charts import build_all

        made = build_all(out, REPO_ROOT / "docs" / "img")
        typer.echo(f"{len(made)} charts written to docs/img/")
    raise typer.Exit(code)


if __name__ == "__main__":
    app()
