"""Charts for the README and the docs (matplotlib, 200 dpi, one colour per area everywhere)."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager  # noqa: E402

from ..config import REPO_ROOT  # noqa: E402

# Categorical slots 1-5 of the validated reference palette, assigned in fixed order.
AREA_COLORS = {"LAB": "#257de0", "GRH": "#f47230", "NUR": "#00b894", "SAL": "#f2a600", "ADM": "#ee7fac"}
AREA_NAMES = {"LAB": "Laboratory", "GRH": "Greenhouse", "NUR": "Nursery", "SAL": "Sales", "ADM": "Administration"}
TEXT, MUTED, GRID = "#191919", "#666666", "#e6e6e6"
DPI = 200


def _style():
    fonts = REPO_ROOT / "assets" / "fonts"
    family = "DejaVu Sans"
    for f in fonts.glob("IBMPlexSans-*.ttf"):
        font_manager.fontManager.addfont(str(f))
        family = "IBM Plex Sans"
    plt.rcParams.update({
        "font.family": family, "font.size": 9, "axes.edgecolor": GRID, "axes.labelcolor": TEXT,
        "xtick.color": MUTED, "ytick.color": MUTED, "axes.titleweight": "semibold", "axes.titlesize": 11,
        "axes.spines.top": False, "axes.spines.right": False, "svg.hashsalt": "payroll", "hatch.linewidth": 0.6,
        "hatch.color": "white",
    })


def _metadata() -> dict:
    return {"Software": None, "Author": None}


def fixed_vs_hours_chart(comparisons: list[dict], out: Path) -> Path:
    """100% bars: the fixed MIX01 rule (hatched) vs the split from real hours, per entry."""
    _style()
    rows = []
    for c in comparisons:
        label = "Greenhouse & nursery\n" + c["date"][:7] if c["entry"] == "GNO" else "Field crew to\n" + c["date"]
        rows.append((label, c))
    fig, ax = plt.subplots(figsize=(8, 0.95 * len(rows) + 1.4))
    y = 0.0
    ticks, labels = [], []
    for label, c in reversed(rows):
        for kind, offset in (("hours", 0.0), ("fixed", 0.36)):
            left = 0.0
            for a in c["areas"]:
                pct = float(a[f"{kind}_pct"])
                fixed = kind == "fixed"
                ax.barh(y + offset, pct, left=left, height=0.32, color=AREA_COLORS[a["area"]],
                        alpha=0.45 if fixed else 1.0, hatch="///" if fixed else None, edgecolor="white",
                        linewidth=1.2)
                if pct >= 6:
                    ax.text(left + pct / 2, y + offset, f"{pct:.0f}%", ha="center", va="center", fontsize=7.5,
                            color="white" if (a["area"] == "LAB" and not fixed) else TEXT,
                            bbox={"boxstyle": "round,pad=0.15", "fc": "white", "ec": "none", "alpha": 0.85}
                            if fixed else None)
                left += pct
            ax.text(100.8, y + offset, "Hours" if kind == "hours" else c["fixed_rule"], va="center", fontsize=7.5,
                    color=MUTED)
        ax.text(-1, y + 0.18, f"max gap {float(c['max_abs_difference_points']):.0f} pts", ha="right", va="center",
                fontsize=7, color=MUTED, transform=ax.transData)
        ticks.append(y + 0.18)
        labels.append(label)
        y += 1.0
    ax.set_yticks(ticks, labels, fontsize=8)
    ax.tick_params(axis="y", pad=62, length=0)
    ax.set_xlim(0, 108)
    ax.set_xticks([0, 25, 50, 75, 100], ["0%", "25%", "50%", "75%", "100%"])
    ax.set_xlabel("Share of the entry's labour cost by area")
    ax.grid(axis="x", color=GRID, linewidth=0.6)
    ax.set_axisbelow(True)
    ax.set_title("Labour cost by area: fixed MIX01 rule (hatched) vs real hours", loc="left", pad=24)
    handles = [plt.Rectangle((0, 0), 1, 1, color=AREA_COLORS[a]) for a in ("LAB", "GRH", "NUR")]
    ax.legend(handles, [AREA_NAMES[a] for a in ("LAB", "GRH", "NUR")], ncol=3, frameon=False, fontsize=8,
              loc="lower left", bbox_to_anchor=(0, 1.0), borderaxespad=0.2)
    ax.set_ylim(-0.35, y - 0.25)
    fig.text(0.01, 0.005, "Synthetic data. MIX01 = 10% LAB / 30% GRH / 60% NUR.", fontsize=7, color=MUTED)
    fig.tight_layout()
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=DPI, metadata=_metadata())
    plt.close(fig)
    return out


def hours_heatmap(minutes_csv: Path, groups: dict[str, str], out: Path) -> Path:
    """Person x area share of minutes (single-hue sequential scale)."""
    _style()
    rows = []
    with open(minutes_csv, encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            if r["employee_id"] in groups:
                total = int(r["total"]) or 1
                rows.append((groups[r["employee_id"]], r["employee_id"],
                             [int(r[a]) / total * 100 for a in ("LAB", "GRH", "NUR")]))
    rows.sort(key=lambda x: (x[0], x[1]))
    from matplotlib.colors import LinearSegmentedColormap

    cmap = LinearSegmentedColormap.from_list("blue", ["#f2f7fd", "#9cc3ee", "#257de0", "#0b3f80"])
    data = [r[2] for r in rows]
    fig, ax = plt.subplots(figsize=(4.6, 0.26 * len(rows) + 1.3))
    im = ax.imshow(data, cmap=cmap, vmin=0, vmax=100, aspect="auto")
    for i, vals in enumerate(data):
        for j, v in enumerate(vals):
            ax.text(j, i, f"{v:.0f}", ha="center", va="center", fontsize=6.5, color="white" if v > 55 else TEXT)
    ax.set_xticks(range(3), ["LAB", "GRH", "NUR"])
    ax.set_yticks(range(len(rows)), [f"{r[1]} · {r[0]}" for r in rows], fontsize=6.5)
    ax.tick_params(length=0)
    for s in ax.spines.values():
        s.set_visible(False)
    ax.xaxis.tick_top()
    ax.set_title("Minutes by area, % of each person (Nov.)", loc="left", fontsize=9, pad=18)
    cb = fig.colorbar(im, ax=ax, fraction=0.05, pad=0.03)
    cb.outline.set_visible(False)
    cb.ax.tick_params(labelsize=7, length=0)
    cb.set_label("% of the person's minutes", fontsize=7)
    fig.text(0.01, 0.005, "Synthetic data. Field crew and greenhouse & nursery operators.", fontsize=6.5, color=MUTED)
    fig.tight_layout()
    fig.savefig(out, dpi=DPI, metadata=_metadata())
    plt.close(fig)
    return out


def time_saved_chart(out: Path) -> Path:
    """Hours of people's work per month: before (8-10 h) vs after (~1.5-2 h, estimate)."""
    _style()
    fig, ax = plt.subplots(figsize=(6.4, 2.2))
    bars = [("Before (manual)", 8, 10, "#666666", "8–10 h"), ("After (estimate)", 1.5, 2, "#257de0", "~1.5–2 h (estimate)")]
    for i, (_label, lo, hi, color, text) in enumerate(reversed(bars)):
        ax.barh(i, lo, color=color, height=0.5, edgecolor="white")
        ax.barh(i, hi - lo, left=lo, color=color, alpha=0.35, hatch="////", height=0.5, edgecolor="white")
        ax.text(hi + 0.15, i, text, va="center", fontsize=8.5, color=TEXT)
    ax.set_yticks([0, 1], [b[0] for b in reversed(bars)])
    ax.set_xlim(0, 12.5)
    ax.set_xlabel("Hours of people's work per monthly close")
    ax.grid(axis="x", color=GRID, linewidth=0.6)
    ax.set_axisbelow(True)
    ax.tick_params(axis="y", length=0)
    ax.set_title("People's time per monthly close", loc="left")
    fig.text(0.01, 0.01, "Hatched = range. 'After' is an estimate, to be measured at the next close.",
             fontsize=7, color=MUTED)
    fig.tight_layout()
    fig.savefig(out, dpi=DPI, metadata=_metadata())
    plt.close(fig)
    return out


def pdf_first_page(pdf: Path, out: Path, resolution: int = 110) -> Path:
    import pdfplumber

    with pdfplumber.open(pdf) as doc:
        doc.pages[0].to_image(resolution=resolution).save(out)
    return out


def build_all(output_root: Path, img_dir: Path) -> list[Path]:
    img_dir.mkdir(parents=True, exist_ok=True)
    comps = []
    for month, mm in (("2026-10", "102026"), ("2026-11", "112026")):
        path = output_root / month / f"fixed_vs_hours_{mm}.json"
        if path.exists():
            with open(path, encoding="utf-8") as fh:
                comps += json.load(fh)["comparison"]
    gno_nov = [c for c in comps if c["entry"] == "GNO" and c["date"].startswith("2026-11")]
    field = sorted({c["date"]: c for c in comps if c["entry"].startswith("FIELD_")}.values(), key=lambda c: c["date"])
    made = [fixed_vs_hours_chart(gno_nov + field, img_dir / "fixed_vs_hours_allocation.png")]
    with open(output_root / "2026-11" / "filing_summary_112026.json", encoding="utf-8") as fh:
        lines = json.load(fh)["lines_detail"]
    groups = {ln["employee_id"]: ("Field crew" if ln["group"] == "FIELD" else "Greenhouse & nursery")
              for ln in lines if ln["group"] in ("FIELD", "GNO")}
    made.append(hours_heatmap(output_root / "2026-11" / "minutes_by_area_112026.csv", groups,
                              img_dir / "hours_share_by_worker.png"))
    made.append(time_saved_chart(img_dir / "time_saved.png"))
    guide = output_root / "2026-11" / "guide_112026.pdf"
    if guide.exists():
        made.append(pdf_first_page(guide, img_dir / "guide_page1.png"))
    return made
