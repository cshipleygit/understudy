# pyright: basic
# (matplotlib's type stubs leave most plotting calls partially unknown, so strict mode
# can't type this module; everything else under src/ stays strict.)
"""Headline chart (SPEC §9.5): success rate by student, without vs with the distilled skill.

Static PNGs for the README, one per GitHub theme (`<picture>` + prefers-color-scheme).
Colours are the dataviz reference palette's categorical slots 1-2 (blue = no skill,
orange = distilled skill), validated for colour-vision deficiency in both modes
(PLAN.md decisions). The Opus ceiling is a neutral reference band, never a series colour.
The data behind it is `results/summary.csv` (the table view).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.axes import Axes
from matplotlib.patches import Rectangle

from understudy.report.aggregate import Summary

STUDENT_ORDER = ["qwen3.5:4b", "qwen3.5:9b", "gemma4:12b"]  # by size
STUDENT_LABEL = {"qwen3.5:4b": "qwen3.5 4B", "qwen3.5:9b": "qwen3.5 9B", "gemma4:12b": "gemma4 12B"}
CONDITION_LABEL = {"C0": "No skill", "C1": "Distilled skill"}
DEFAULT_TITLE = "Success on held-out tasks, without and with the distilled skill"


@dataclass(frozen=True)
class Theme:
    surface: str
    ink: str
    ink2: str
    muted: str
    grid: str
    axis: str
    series: tuple[str, str]


LIGHT = Theme(
    "#fcfcfb", "#0b0b0b", "#52514e", "#898781", "#e1e0d9", "#c3c2b7", ("#2a78d6", "#eb6834")
)
DARK = Theme(
    "#1a1a19", "#f0efec", "#c3c2b7", "#898781", "#2c2c2a", "#383835", ("#3987e5", "#d95926")
)


def _bar(ax: Axes, x: float, width: float, height: float, color: str) -> None:
    """A plain bar from the baseline. (matplotlib's rounded boxes round in data units, which
    smears on a 0-100 axis, so data-ends stay square here.)"""
    if height > 0:
        ax.bar(x, height, width=width, align="edge", color=color, linewidth=0, zorder=2)


def headline(
    summaries: list[Summary],
    out: Path,
    theme: Theme,
    *,
    title: str | None = None,
    subtitle: str = "",
) -> Path:
    title = title or DEFAULT_TITLE
    rows = {(s.model, s.condition): s for s in summaries}
    models = [m for m in STUDENT_ORDER if any((m, c) in rows for c in CONDITION_LABEL)]
    ceiling = rows.get(("claude-opus-5-5", "CEIL"))

    fig, ax = plt.subplots(figsize=(8, 4.6), dpi=200)
    fig.patch.set_facecolor(theme.surface)
    ax.set_facecolor(theme.surface)

    group, bw, gap = 1.0, 0.17, 0.012  # narrow bars, a hairline of surface between the pair
    for i, model in enumerate(models):
        for j, cond in enumerate(CONDITION_LABEL):
            s = rows.get((model, cond))
            if s is None:
                continue
            x = i * group + (j - 1) * (bw + gap) + gap / 2
            h = s.rate * 100
            _bar(ax, x, bw, h, theme.series[j])
            cx = x + bw / 2
            ax.plot(
                [cx, cx],
                [s.wilson_lo * 100, s.wilson_hi * 100],
                color=theme.ink2,
                lw=1.2,
                solid_capstyle="butt",
                zorder=3,
            )
            ax.text(
                cx,
                s.wilson_hi * 100 + 2,
                f"{h:.0f}%",
                ha="center",
                va="bottom",
                fontsize=8,
                color=theme.ink2,
            )

    if ceiling is not None:
        lo, hi, mid = ceiling.wilson_lo * 100, ceiling.wilson_hi * 100, ceiling.rate * 100
        ax.axhspan(lo, hi, color=theme.muted, alpha=0.15, linewidth=0, zorder=0)
        ax.axhline(mid, color=theme.muted, lw=1.2, ls=(0, (4, 3)), zorder=1)
        ax.text(
            len(models) - 0.5,
            mid + 1.5,
            f"Opus 5.5 ceiling {mid:.0f}%",
            ha="right",
            va="bottom",
            fontsize=8,
            color=theme.ink2,
        )

    ax.set_xlim(-0.6, len(models) - 0.4)
    ax.set_ylim(0, 105)
    ax.set_xticks(range(len(models)), [STUDENT_LABEL.get(m, m) for m in models])
    ax.set_yticks(range(0, 101, 25), [f"{v}%" for v in range(0, 101, 25)])
    ax.tick_params(colors=theme.muted, labelcolor=theme.ink2, length=0, labelsize=9)
    ax.grid(axis="y", color=theme.grid, linewidth=0.6)
    ax.set_axisbelow(True)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(theme.axis)

    handles = [Rectangle((0, 0), 1, 1, facecolor=c, linewidth=0) for c in theme.series]
    leg = ax.legend(
        handles,
        list(CONDITION_LABEL.values()),
        loc="upper left",
        frameon=False,
        fontsize=9,
        ncols=2,
        bbox_to_anchor=(0, 1.09),
    )
    for t in leg.get_texts():
        t.set_color(theme.ink2)

    fig.text(0.06, 0.965, title, fontsize=12, color=theme.ink, ha="left", va="top", weight="bold")
    if subtitle:
        fig.text(0.06, 0.915, subtitle, fontsize=8.5, color=theme.ink2, ha="left", va="top")
    top = 0.82 - 0.03 * subtitle.count("\n")  # each extra line pushes the plot down
    fig.subplots_adjust(left=0.08, right=0.98, top=top, bottom=0.1)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, facecolor=theme.surface)
    plt.close(fig)
    return out


MODE_LABEL = {
    "runtime_error": "Runtime\nerror",
    "turn_limit": "Hit the\nturn limit",
    "no_attempt": "Never\nacted",
    "not_built": "Tried, never\nbuilt it",
    "wrong_behaviour": "Built, wrong\nbehaviour",
    "wrong_details": "Built, wrong\ndetails",
    "weak_note": "Work note\nfailed judge",
}
# One-hue sequential ramps (count of failed runs), light -> dark in each mode.
_RAMP = {"light": ("#eaf1fb", "#1d5fae"), "dark": ("#1f2a36", "#6fa6ea")}


def _mix(a: str, b: str, t: float) -> str:
    pa = [int(a[i : i + 2], 16) for i in (1, 3, 5)]
    pb = [int(b[i : i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(pa, pb, strict=True))


def _luma(c: str) -> float:
    r, g, b = (int(c[i : i + 2], 16) / 255 for i in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def failure_modes(
    rows: list[tuple[str, int, int, dict[str, int]]],
    out: Path,
    theme: Theme,
    ramp: tuple[str, str],
    *,
    title: str,
    subtitle: str = "",
) -> Path:
    """A count table shaded by one hue: rows are model x condition (label, failed, runs,
    counts by mode), columns the failure modes. Every cell carries its number, so colour
    is never the only carrier; `results/failure_modes.csv` is the table view."""
    modes = list(MODE_LABEL)
    peak = max((n for _, _, _, c in rows for n in c.values()), default=1) or 1
    fig, ax = plt.subplots(figsize=(9.5, 0.42 * len(rows) + 1.9), dpi=200)
    fig.patch.set_facecolor(theme.surface)
    ax.set_facecolor(theme.surface)
    gap = 0.04  # a hairline of surface between cells
    for i, (_, _, _, counts) in enumerate(rows):
        for j, mode in enumerate(modes):
            n = counts.get(mode, 0)
            fill = _mix(ramp[0], ramp[1], n / peak) if n else theme.surface
            ax.add_patch(
                Rectangle((j + gap, i + gap), 1 - 2 * gap, 1 - 2 * gap, facecolor=fill, lw=0)
            )
            ink = theme.muted if not n else ("#ffffff" if _luma(fill) < 0.45 else "#0b0b0b")
            ax.text(j + 0.5, i + 0.5, str(n), ha="center", va="center", fontsize=9, color=ink)
    ax.set_xlim(0, len(modes))
    ax.set_ylim(len(rows), 0)
    ax.set_xticks([j + 0.5 for j in range(len(modes))], [MODE_LABEL[m] for m in modes])
    ax.xaxis.tick_top()
    for label in ax.get_xticklabels():
        label.set_fontsize(7.5)
    ax.set_yticks(
        [i + 0.5 for i in range(len(rows))],
        [f"{label}  ({failed} of {runs} failed)" for label, failed, runs, _ in rows],
    )
    ax.tick_params(length=0, labelsize=8.5, labelcolor=theme.ink2)
    for side in ax.spines.values():
        side.set_visible(False)
    fig.text(0.02, 0.975, title, fontsize=12, color=theme.ink, ha="left", va="top", weight="bold")
    if subtitle:
        fig.text(0.02, 0.92, subtitle, fontsize=8.5, color=theme.ink2, ha="left", va="top")
    fig.subplots_adjust(left=0.31, right=0.99, top=0.70 - 0.03 * subtitle.count("\n"), bottom=0.02)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, facecolor=theme.surface)
    plt.close(fig)
    return out


def failure_modes_pair(
    rows: list[tuple[str, int, int, dict[str, int]]], out_dir: Path, *, title: str, subtitle: str
) -> list[Path]:
    return [
        failure_modes(
            rows, out_dir / f"failure-modes-{n}.png", t, _RAMP[n], title=title, subtitle=subtitle
        )
        for n, t in (("light", LIGHT), ("dark", DARK))
    ]


def headline_pair(
    summaries: list[Summary], out_dir: Path, subtitle: str = "", title: str | None = None
) -> list[Path]:
    return [
        headline(summaries, out_dir / f"headline-{name}.png", theme, title=title, subtitle=subtitle)
        for name, theme in (("light", LIGHT), ("dark", DARK))
    ]
