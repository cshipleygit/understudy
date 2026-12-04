"""README graphics beyond the headline and failure-mode charts.

Reads only committed data (`results/runs.csv`, `results/summary.csv`) and writes:

- `results/by-family-{light,dark}.png`: success by task family, no skill -> distilled skill
- `results/cost-{light,dark}.png`: success rate vs cost per successful task
- `docs/img/pipeline-{light,dark}.svg`: how the pipeline fits together

Colours are the same validated theme as `understudy.report.charts` (blue = no skill,
orange = distilled skill, Opus = neutral reference).
Usage: `uv run python scripts/make_graphics.py`.
"""

from __future__ import annotations

import csv
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.axes import Axes
from matplotlib.figure import Figure
from matplotlib.lines import Line2D

from understudy.report.charts import DARK, LIGHT, STUDENT_LABEL, STUDENT_ORDER, Theme

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"
IMG = ROOT / "docs" / "img"
OPUS = "claude-opus-5-5"
KWH_USD = 0.187  # same rate as the write-up's cost table
FAMILY_LABEL = {
    "F1-incident": "F1  Incident investigation",
    "F2-catalog": "F2  Catalog items",
    "F3-business-rule": "F3  Business rules",
    "F4-atf": "F4  ATF tests",
}
THEMES = (("light", LIGHT), ("dark", DARK))


def _style(ax: Axes, theme: Theme) -> None:
    ax.set_facecolor(theme.surface)
    ax.tick_params(colors=theme.muted, labelcolor=theme.ink2, length=0, labelsize=8.5)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(theme.axis)
    ax.set_axisbelow(True)


def _titles(fig: Figure, theme: Theme, title: str, subtitle: str, x: float = 0.02) -> None:
    fig.text(x, 0.965, title, fontsize=12, color=theme.ink, ha="left", va="top", weight="bold")
    fig.text(x, 0.905, subtitle, fontsize=8.5, color=theme.ink2, ha="left", va="top")


# --------------------------------------------------------------------------- by family


def family_counts() -> dict[tuple[str, str, str], tuple[int, int]]:
    """(model, condition, family) -> (successes, runs); harness errors are excluded."""
    acc: dict[tuple[str, str, str], list[int]] = defaultdict(lambda: [0, 0])
    with (RESULTS / "runs.csv").open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["variant"] != "headline" or r["split"] != "test":
                continue
            if r["status"] == "harness_error":
                continue
            a = acc[(r["model"], r["condition"], r["family"])]
            a[0] += r["success"] == "True"
            a[1] += 1
    return {k: (v[0], v[1]) for k, v in acc.items()}


def by_family(out: Path, theme: Theme) -> Path:
    counts = family_counts()
    fams = list(FAMILY_LABEL)
    models = STUDENT_ORDER
    blue, orange = theme.series
    fig, axes = plt.subplots(1, len(fams), figsize=(10, 3.5), dpi=200, sharey=True)
    fig.patch.set_facecolor(theme.surface)
    for ax, fam in zip(axes, fams, strict=True):
        _style(ax, theme)
        ok, n = counts[(OPUS, "CEIL", fam)]
        ceil = 100 * ok / n
        ax.axvline(ceil, color=theme.muted, lw=1.2, ls=(0, (4, 3)), zorder=1)
        ax.text(
            ceil,
            -0.75,
            f"Opus {ok}/{n}",
            ha="center",
            va="bottom",
            fontsize=7.5,
            color=theme.ink2,
            bbox={"facecolor": theme.surface, "edgecolor": "none", "pad": 1.5},
            zorder=4,
        )
        for i, m in enumerate(models):
            k0, n0 = counts[(m, "C0", fam)]
            k1, n1 = counts[(m, "C1", fam)]
            x0, x1 = 100 * k0 / n0, 100 * k1 / n1
            ax.plot([x0, x1], [i, i], color=theme.axis, lw=2, zorder=2, solid_capstyle="butt")
            if x0 == x1:  # no change: one dot, half each colour, so neither hides the other
                ax.plot(
                    x0,
                    i,
                    "o",
                    ms=7.5,
                    fillstyle="left",
                    markerfacecolor=blue,
                    markerfacecoloralt=orange,
                    mec=theme.surface,
                    mew=1.5,
                    zorder=3,
                )
            else:
                for x, c in ((x0, blue), (x1, orange)):
                    ax.plot(x, i, "o", ms=7.5, color=c, mec=theme.surface, mew=1.5, zorder=3)
            # Label the skill dot with its count; put it on the side away from the other dot.
            right = x1 >= x0
            ax.text(
                x1 + (5 if right else -5),
                i,
                f"{k1}/{n1}",
                ha="left" if right else "right",
                va="center",
                fontsize=7.5,
                color=theme.ink2,
            )
        ax.set_xlim(-8, 108)
        ax.set_ylim(len(models) - 0.4, -1.0)
        ax.set_xticks([0, 50, 100], ["0%", "50%", "100%"])
        ax.grid(axis="x", color=theme.grid, linewidth=0.6)
        ax.set_title(FAMILY_LABEL[fam], fontsize=9, color=theme.ink, loc="left", pad=6)
    axes[0].set_yticks(range(len(models)), [STUDENT_LABEL[m] for m in models])
    handles = [
        Line2D([], [], marker="o", ls="", ms=7, color=blue, label="No skill"),
        Line2D([], [], marker="o", ls="", ms=7, color=orange, label="Distilled skill"),
        Line2D([], [], color=theme.muted, lw=1.2, ls=(0, (4, 3)), label="Opus 5.5 ceiling"),
    ]
    leg = fig.legend(
        handles=handles,
        loc="upper left",
        bbox_to_anchor=(0.115, 0.83),
        ncols=3,
        frameon=False,
        fontsize=8.5,
    )
    for t in leg.get_texts():
        t.set_color(theme.ink2)
    _titles(
        fig,
        theme,
        "Where the skill helps: success by task family",
        "Held-out tasks, 12-15 runs per student per family (Opus 8-10). Labels: successes/runs"
        " with the skill. Directional: few tasks per family.",
    )
    fig.subplots_adjust(left=0.115, right=0.985, top=0.68, bottom=0.09, wspace=0.12)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, facecolor=theme.surface)
    plt.close(fig)
    return out


# --------------------------------------------------------------------------- cost


def summary_rows() -> dict[tuple[str, str], dict[str, str]]:
    with (RESULTS / "summary.csv").open(encoding="utf-8") as f:
        return {(r["model"], r["condition"]): r for r in csv.DictReader(f)}


def cost_per_success(r: dict[str, str]) -> float:
    per_run = float(r["mean_usd"]) or float(r["mean_gpu_wh"] or 0) * KWH_USD / 1000
    return per_run / float(r["rate"])


LABEL_AT = {
    "gemma4:12b": (0.84, 0, "right", "center"),
    "qwen3.5:4b": (0.9, -5, "right", "top"),
    "qwen3.5:9b": (0.86, 2, "right", "bottom"),
}


def cost(out: Path, theme: Theme) -> Path:
    rows = summary_rows()
    blue, orange = theme.series
    fig, ax = plt.subplots(figsize=(8, 4.4), dpi=200)
    fig.patch.set_facecolor(theme.surface)
    _style(ax, theme)
    ax.set_xscale("log")
    for m in STUDENT_ORDER:
        a, b = rows[(m, "C0")], rows[(m, "C1")]
        p0 = (cost_per_success(a), 100 * float(a["rate"]))
        p1 = (cost_per_success(b), 100 * float(b["rate"]))
        ax.annotate(
            "",
            xy=p1,
            xytext=p0,
            arrowprops={
                "arrowstyle": "-|>,head_length=0.5,head_width=0.25",
                "color": theme.axis,
                "lw": 1.6,
                "shrinkA": 6,
                "shrinkB": 6,
            },
            zorder=2,
        )
        ax.plot(*p0, "o", ms=8, color=blue, mec=theme.surface, mew=1.5, zorder=3)
        ax.plot(*p1, "o", ms=8, color=orange, mec=theme.surface, mew=1.5, zorder=3)
        # (x factor, y offset, ha, va) per student, placed by hand so labels don't collide
        fx, dy, ha, va = LABEL_AT[m]
        ax.text(
            p1[0] * fx,
            p1[1] + dy,
            f"{STUDENT_LABEL[m]}\n{p1[1]:.0f}% · ${p1[0]:.4f}",
            ha=ha,
            va=va,
            fontsize=7.5,
            color=theme.ink2,
            linespacing=1.3,
        )
    o = rows[(OPUS, "CEIL")]
    po = (cost_per_success(o), 100 * float(o["rate"]))
    ax.plot(*po, "D", ms=8, color=theme.ink2, mec=theme.surface, mew=1.5, zorder=3)
    ax.text(
        po[0] * 0.86,
        po[1],
        f"Opus 5.5 (API)\n{po[1]:.0f}% · ${po[0]:.2f}",
        ha="right",
        va="center",
        fontsize=7.5,
        color=theme.ink2,
        linespacing=1.3,
    )
    ax.set_xlim(0.0004, 0.5)
    ax.set_ylim(0, 100)
    ticks = [0.001, 0.01, 0.1]
    ax.set_xticks(ticks, [f"${t:g}" for t in ticks])
    ax.minorticks_off()
    ax.set_yticks(range(0, 101, 25), [f"{v}%" for v in range(0, 101, 25)])
    ax.grid(axis="both", color=theme.grid, linewidth=0.6)
    ax.set_xlabel("Cost per successful task (log scale)", fontsize=8.5, color=theme.ink2)
    ax.set_ylabel("Success on held-out tasks", fontsize=8.5, color=theme.ink2)
    handles = [
        Line2D([], [], marker="o", ls="", ms=7, color=blue, label="Student, no skill"),
        Line2D([], [], marker="o", ls="", ms=7, color=orange, label="Student, distilled skill"),
        Line2D([], [], marker="D", ls="", ms=6.5, color=theme.ink2, label="Opus 5.5 ceiling"),
    ]
    leg = ax.legend(
        handles=handles,
        loc="upper left",
        bbox_to_anchor=(0, 1.12),
        ncols=3,
        frameon=False,
        fontsize=8.5,
    )
    for t in leg.get_texts():
        t.set_color(theme.ink2)
    _titles(
        fig,
        theme,
        "The skill makes local runs better and cheaper",
        "Local cost is GPU energy only at $0.187/kWh (a lower bound); Opus is the API bill.\n"
        "Arrows go from no skill to distilled skill for the same student.",
        x=0.06,
    )
    fig.subplots_adjust(left=0.1, right=0.98, top=0.74, bottom=0.12)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, facecolor=theme.surface)
    plt.close(fig)
    return out


# --------------------------------------------------------------------------- pipeline


def _box(
    x: int, y: int, w: int, h: int, title: str, lines: list[str], stroke: str, t: Theme
) -> str:
    out = [
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{t.surface}" '
        f'stroke="{stroke}" stroke-width="1.5"/>',
        f'<text x="{x + 14}" y="{y + 24}" class="h">{title}</text>',
    ]
    for i, line in enumerate(lines):
        out.append(f'<text x="{x + 14}" y="{y + 46 + 17 * i}" class="b">{line}</text>')
    return "\n".join(out)


def _arrow(x1: float, y1: float, x2: float, y2: float, color: str, dash: bool = False) -> str:
    d = ' stroke-dasharray="5 4"' if dash else ""
    return (
        f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}" stroke-width="1.6"'
        f'{d} marker-end="url(#a-{color[1:]})"/>'
    )


def pipeline_svg(t: Theme) -> str:
    blue, orange = t.series
    W, H = 1200, 520
    bw, bh = 200, 104
    xs = [30, 290, 550, 810]
    top, bot = 92, 322
    parts: list[str] = []
    # lane labels
    parts.append('<text x="30" y="74" class="lane">TEACH  ·  train tasks only</text>')
    parts.append('<text x="30" y="304" class="lane">TEST  ·  held-out tasks only</text>')
    # top lane
    parts.append(
        _box(
            xs[0],
            top,
            bw,
            bh,
            "13 train tasks",
            ["4 families, YAML,", "fixtures + exact checks"],
            t.axis,
            t,
        )
    )
    parts.append(
        _box(
            xs[1],
            top,
            bw,
            bh,
            "Opus 5.5 teacher",
            ["solves each task", "through the MCP tools"],
            t.ink2,
            t,
        )
    )
    parts.append(
        _box(
            xs[2],
            top,
            bw,
            bh,
            "Full traces",
            ["tool calls, arguments,", "errors and retries"],
            t.axis,
            t,
        )
    )
    parts.append(
        _box(
            xs[3],
            top,
            bw,
            bh,
            "Opus distils",
            ["reads its own traces,", "writes the how-to guide"],
            t.ink2,
            t,
        )
    )
    # skill (orange: the distilled skill, as in the charts)
    sx, sy, sw = 1040, top, 130
    mid = sx + sw / 2
    parts.append(
        f'<rect x="{sx}" y="{sy}" width="{sw}" height="{bh}" rx="8" fill="{orange}" '
        f'fill-opacity="0.12" stroke="{orange}" stroke-width="2"/>'
        f'<text x="{mid}" y="{sy + 30}" class="h" text-anchor="middle">SKILL.md</text>'
        f'<text x="{mid}" y="{sy + 52}" class="b" text-anchor="middle">one per family</text>'
        f'<text x="{mid}" y="{sy + 69}" class="b" text-anchor="middle">~1.4K tokens</text>'
    )
    for i in range(3):
        parts.append(_arrow(xs[i] + bw + 4, top + bh / 2, xs[i + 1] - 6, top + bh / 2, t.muted))
    parts.append(_arrow(xs[3] + bw + 4, top + bh / 2, sx - 6, top + bh / 2, t.muted))
    # leak check gate between lanes
    gx, gy = sx + sw / 2, 236
    parts.append(_arrow(gx, sy + bh + 4, gx, gy - 16, orange))
    parts.append(
        f'<rect x="{gx - 62}" y="{gy - 14}" width="124" height="28" rx="14" fill="{t.surface}" '
        f'stroke="{orange}" stroke-width="1.5"/>'
        f'<text x="{gx}" y="{gy + 5}" class="s" text-anchor="middle">leakcheck</text>'
    )
    # bottom lane
    parts.append(
        _box(
            xs[0],
            bot,
            bw,
            bh,
            "17 held-out tasks",
            ["never seen by the", "teacher or the distiller"],
            t.axis,
            t,
        )
    )
    # students box wider, with condition chips
    stx, stw = xs[1], 460
    parts.append(
        f'<rect x="{stx}" y="{bot}" width="{stw}" height="{bh}" rx="8" fill="{t.surface}" '
        f'stroke="{t.ink2}" stroke-width="1.5"/>'
        f'<text x="{stx + 14}" y="{bot + 24}" class="h">Students on a 12 GB GPU (Ollama)</text>'
        f'<text x="{stx + 14}" y="{bot + 46}" class="b">qwen3.5 4B · qwen3.5 9B · gemma4 12B,'
        f" 3 runs per task</text>"
    )
    chip_y = bot + 64
    chips = [
        ("no skill", blue, 0.12),
        ("distilled skill", orange, 0.12),
        ("Opus ceiling", t.muted, 0.12),
    ]
    cx = stx + 14
    for label, col, op in chips:
        w = 16 + 7.6 * len(label)
        parts.append(
            f'<rect x="{cx}" y="{chip_y}" width="{w}" height="26" rx="13" fill="{col}" '
            f'fill-opacity="{op}" stroke="{col}" stroke-width="1.5"/>'
            f'<text x="{cx + w / 2}" y="{chip_y + 17.5}" class="s" '
            f'text-anchor="middle">{label}</text>'
        )
        cx += w + 10
    # skill into the students' prompt: from the gate down, left, then into the box
    parts.append(
        f'<path d="M {gx} {gy + 16} V 290 H {stx + stw - 60} V {bot - 6}" fill="none" '
        f'stroke="{orange}" stroke-width="1.6" marker-end="url(#a-{orange[1:]})"/>'
    )
    parts.append(_arrow(xs[0] + bw + 4, bot + bh / 2, stx - 6, bot + bh / 2, t.muted))
    gx2 = stx + stw + 60
    parts.append(_arrow(stx + stw + 4, bot + bh / 2, gx2 - 6, bot + bh / 2, t.muted))
    parts.append(
        _box(
            gx2,
            bot,
            W - 30 - gx2,
            bh,
            "Grader",
            ["re-queries the instance;", "LLM judge for work notes", "then clean-up + rescan"],
            t.ink2,
            t,
        )
    )
    # shared footer band: the tool layer
    fy = 466
    parts.append(
        f'<rect x="30" y="{fy}" width="{W - 60}" height="34" rx="8" fill="{t.grid}" '
        f'stroke="none"/>'
        f'<text x="{W / 2}" y="{fy + 22}" class="s" text-anchor="middle">'
        f"Every model: same loop and prompt template · switchboard MCP server · 10-20 tools per"
        f" family · 30 turns · 60 tool calls · personal developer instance</text>"
    )
    markers = "".join(
        f'<marker id="a-{c[1:]}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" '
        f'markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" '
        f'fill="{c}"/></marker>'
        for c in {t.muted, orange}
    )
    font = "-apple-system, 'Segoe UI', Helvetica, Arial, sans-serif"
    style = (
        f"text{{font-family:{font};fill:{t.ink2}}}"
        f".t{{font-size:20px;font-weight:700;fill:{t.ink}}}"
        f".h{{font-size:15px;font-weight:600;fill:{t.ink}}}"
        f".b{{font-size:13px}}.s{{font-size:12.5px;fill:{t.ink}}}"
        f".lane{{font-size:11.5px;font-weight:600;letter-spacing:1.2px;fill:{t.muted}}}"
    )
    body = "\n".join(parts)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" '
        f'height="{H}" role="img" aria-label="understudy pipeline: Opus solves train tasks, '
        f"distils its traces into a SKILL.md per family, which passes a leak check; small local "
        f'models attempt held-out tasks with and without it; a grader checks the instance.">'
        f"<defs>{markers}<style>{style}</style></defs>"
        f'<rect width="{W}" height="{H}" rx="12" fill="{t.surface}"/>'
        f'<text x="30" y="40" class="t">How understudy works</text>\n{body}</svg>\n'
    )


def main() -> None:
    written: list[Path] = []
    for name, theme in THEMES:
        written.append(by_family(RESULTS / f"by-family-{name}.png", theme))
        written.append(cost(RESULTS / f"cost-{name}.png", theme))
        svg = IMG / f"pipeline-{name}.svg"
        svg.parent.mkdir(parents=True, exist_ok=True)
        svg.write_text(pipeline_svg(theme), encoding="utf-8")
        written.append(svg)
    for p in written:
        print(p.relative_to(ROOT))


if __name__ == "__main__":
    main()
