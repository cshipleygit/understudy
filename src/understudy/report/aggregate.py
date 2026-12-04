"""Per-run metrics, Wilson intervals and the paired bootstrap (SPEC §9.3).

- Success rate per model x condition = the mean of per-task success rates (each task
  weighs the same however many repeats it has). Its 95% interval is Wilson's, computed
  on all runs; repeats of one task aren't independent, so that interval is optimistic
  and the write-up says so.
- Skill effect per model = mean over tasks of (C1 rate - C0 rate), with a paired
  bootstrap 95% interval that resamples tasks (10,000 resamples, fixed seed).
"""

from __future__ import annotations

import csv
import json
import math
import random
import re
from collections import defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from understudy.variants import variant_of

# <date>-<time>-<task>-<model, ":" as "_">-<condition>-<4 hex>
_RUN_ID = re.compile(
    r"^\d{8}-\d{6}-(?P<task>F\d+-T\d+)-(?P<model>.+)-(?P<condition>C[0-3]|CEIL)-[0-9a-f]{4}$"
)


@dataclass(frozen=True)
class RunRow:
    run_id: str
    model: str
    condition: str
    family: str
    task_id: str
    status: str
    success: bool
    partial: float
    turns: int
    tool_calls: int
    invalid_calls: int
    input_tokens: int
    output_tokens: int
    usd: float
    wall_s: float
    context_overflow: bool
    split: str = "test"
    judge_pending: bool = False
    gpu_wh: float | None = None
    grading: str = "checks and judge"
    variant: str = "headline"  # "headline" or the ablation label (understudy.variants)


@dataclass(frozen=True)
class Summary:
    model: str
    condition: str
    tasks: int
    runs: int
    successes: int
    rate: float
    wilson_lo: float
    wilson_hi: float
    mean_partial: float
    mean_tool_calls: float
    mean_usd: float
    mean_wall_s: float
    mean_gpu_wh: float | None
    context_overflows: int
    grading: str = "checks and judge"


@dataclass(frozen=True)
class FailedRun:
    run_id: str
    model: str
    condition: str
    task_id: str
    detail: str


@dataclass(frozen=True)
class JudgeCheck:
    """One out-of-sample judge check (`scripts/calibrate_judge.py oos*-score`)."""

    name: str
    agree: int
    of: int
    needed: int

    @property
    def passed(self) -> bool:
        return self.agree >= self.needed


def judge_checks(calibration_dir: Path) -> list[JudgeCheck]:
    """Out-of-sample checks in the order run (`-oos-` sorts before `-oos2-`)."""
    out: list[JudgeCheck] = []
    for path in sorted(calibration_dir.glob("*-oos*-agreement.json")):
        data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        name = path.name.removesuffix("-agreement.json")
        out.append(JudgeCheck(name, int(data["agree"]), int(data["of"]), int(data["needed"])))
    return out


def exact_only_note(checks: list[JudgeCheck]) -> str:
    """What every table must say when the judge failed (SPEC §5.3)."""
    scores = " and ".join(f"{c.agree}/{c.of}" for c in checks)
    needed = "/".join(sorted({str(c.needed) for c in checks}))
    return (
        f"exact checks only; judge agreement on fresh cases {scores} (needed {needed}); "
        "success is an upper bound on the SPEC 5.1 success rate"
    )


def exact_grade(checks: list[dict[str, Any]]) -> tuple[bool, float]:
    """(success, partial) from the deterministic checks alone."""
    if not checks:
        raise ValueError("a run with no deterministic checks can't be graded without the judge")
    total = sum(float(c["weight"]) for c in checks)
    earned = sum(float(c["weight"]) for c in checks if c["passed"])
    return all(bool(c["passed"]) for c in checks), round(earned / total, 4) if total else 0.0


def _mean_known(values: list[float | None]) -> float | None:
    known = [v for v in values if v is not None]
    return round(sum(known) / len(known), 4) if known else None


def wilson(k: int, n: int, z: float = 1.959964) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def paired_bootstrap(
    diffs: list[float], iters: int = 10_000, seed: int = 20261124
) -> tuple[float, float, float]:
    """Mean of per-task differences and its 95% percentile interval."""
    if not diffs:
        return (0.0, 0.0, 0.0)
    rng = random.Random(seed)  # noqa: S311 - reproducible resampling, not security
    n = len(diffs)
    means = sorted(sum(rng.choice(diffs) for _ in range(n)) / n for _ in range(iters))
    return (sum(diffs) / n, means[int(0.025 * iters)], means[int(0.975 * iters) - 1])


def _task_rates(rows: list[RunRow]) -> dict[str, float]:
    by_task: dict[str, list[bool]] = defaultdict(list)
    for r in rows:
        by_task[r.task_id].append(r.success)
    return {t: sum(v) / len(v) for t, v in by_task.items()}


def summarise(rows: list[RunRow]) -> list[Summary]:
    """Counted runs only: `harness_error` runs are re-run, listed, and not counted."""
    groups: dict[tuple[str, str], list[RunRow]] = defaultdict(list)
    for r in rows:
        if r.status != "harness_error":
            groups[(r.model, r.condition)].append(r)
    out: list[Summary] = []
    for (model, cond), rs in sorted(groups.items()):
        rates = _task_rates(rs)
        k = sum(r.success for r in rs)
        lo, hi = wilson(k, len(rs))
        out.append(
            Summary(
                model=model,
                condition=cond,
                tasks=len(rates),
                runs=len(rs),
                successes=k,
                rate=round(sum(rates.values()) / len(rates), 4),
                wilson_lo=round(lo, 4),
                wilson_hi=round(hi, 4),
                mean_partial=round(sum(r.partial for r in rs) / len(rs), 4),
                mean_tool_calls=round(sum(r.tool_calls for r in rs) / len(rs), 2),
                mean_usd=round(sum(r.usd for r in rs) / len(rs), 6),
                mean_wall_s=round(sum(r.wall_s for r in rs) / len(rs), 2),
                mean_gpu_wh=_mean_known([r.gpu_wh for r in rs]),
                context_overflows=sum(r.context_overflow for r in rs),
                grading=rs[0].grading,
            )
        )
    return out


def skill_effect(
    rows: list[RunRow], model: str, treated: str = "C1", base: str = "C0"
) -> tuple[float, float, float, int]:
    """(mean diff, lo, hi, tasks) over tasks that have both conditions."""
    counted = [r for r in rows if r.model == model and r.status != "harness_error"]
    a = _task_rates([r for r in counted if r.condition == treated])
    b = _task_rates([r for r in counted if r.condition == base])
    shared = sorted(set(a) & set(b))
    mean, lo, hi = paired_bootstrap([a[t] - b[t] for t in shared])
    return (mean, lo, hi, len(shared))


def _sum(d: dict[str, Any], *keys: str) -> int:
    return sum(int(d.get(k, 0)) for k in keys)


def _wh(gpu: dict[str, Any] | None) -> float | None:
    return float(gpu["wh"]) if gpu else None


def judge_pending(meta: dict[str, Any]) -> bool:
    """A graded run whose task is judged but has no judge result yet (`--no-judge`)."""
    grade = meta.get("grade")
    return bool(grade) and grade.get("judge") is None and "judge_records" in meta.get("context", {})


def harness_errors(runs_dir: Path, split: str = "test") -> list[FailedRun]:
    """Runs that don't count, listed so nothing is quietly dropped (SPEC §5.1)."""
    out: list[FailedRun] = []
    for path in sorted(runs_dir.glob("*.meta.json")):
        meta: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        if meta.get("status") == "harness_error" and meta.get("split") == split:
            out.append(
                FailedRun(
                    run_id=meta["run_id"],
                    model=meta["model"],
                    condition=meta["condition"],
                    task_id=meta["task_id"],
                    detail=str(meta.get("status_detail") or ""),
                )
            )
    return out


def unrecorded_runs(runs_dir: Path, task_ids: set[str]) -> list[FailedRun]:
    """Runs on `task_ids` that left a trace but no record (the batch was stopped or crashed
    before `<run_id>.meta.json` was written). Not counted, so they are listed too."""
    out: list[FailedRun] = []
    for path in sorted(runs_dir.glob("*.jsonl")):
        found = _RUN_ID.match(path.stem)
        if not found or found["task"] not in task_ids:
            continue
        if (runs_dir / f"{path.stem}.meta.json").exists():
            continue
        out.append(
            FailedRun(
                run_id=path.stem,
                model=_start_model(path) or found["model"],
                condition=found["condition"],
                task_id=found["task"],
                detail="no run record: stopped or crashed before it was written",
            )
        )
    return out


def _start_model(trace: Path) -> str | None:
    for line in trace.read_text(encoding="utf-8").splitlines():
        try:
            event: dict[str, Any] = json.loads(line)
        except json.JSONDecodeError:  # a line cut off by the interruption
            continue
        if event.get("kind") == "start":
            return str(event["model"]) if event.get("model") else None
    return None


def load_rows(runs_dir: Path, exact_only: str | None = None) -> list[RunRow]:
    """Graded runs from `<run_id>.meta.json` files (ungraded and ad-hoc runs are skipped;
    failed runs have no grade and are listed by `harness_errors`).

    With `exact_only` (the note from `exact_only_note`), success and partial come from the
    deterministic checks, any judge result is ignored, and each row carries the note."""
    rows: list[RunRow] = []
    for path in sorted(runs_dir.glob("*.meta.json")):
        meta: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        grade = meta.get("grade")
        if not grade or meta.get("task_id") == "adhoc":
            continue
        tot = meta.get("totals", {})
        usage = tot.get("usage", {})
        stats = tot.get("tool_stats", {})
        if exact_only is None:
            success, partial = bool(grade["success"]), float(grade["partial"])
        else:
            success, partial = exact_grade(grade["checks"])
        rows.append(
            RunRow(
                run_id=meta["run_id"],
                model=meta["model"],
                condition=meta["condition"],
                family=meta["family"],
                task_id=meta["task_id"],
                status=meta.get("status") or "unknown",
                success=success,
                partial=partial,
                turns=int(tot.get("turns", 0)),
                tool_calls=int(stats.get("calls", 0)),
                invalid_calls=_sum(stats, "unknown_tool", "invalid_arguments"),
                input_tokens=_sum(usage, "input_tokens", "cache_read_tokens", "cache_write_tokens"),
                output_tokens=int(usage.get("output_tokens", 0)),
                usd=float(tot.get("usd", 0.0)),
                wall_s=float(tot.get("wall_s", 0.0)),
                context_overflow=bool(tot.get("context_overflow", False)),
                split=str(meta.get("split", "")),
                judge_pending=exact_only is None and judge_pending(meta),
                gpu_wh=_wh(tot.get("gpu")),
                grading=exact_only or "checks and judge",
                variant=variant_of(meta).label,
            )
        )
    return rows


def write_csv(path: Path, items: list[Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    dicts = [asdict(i) for i in items]
    with path.open("w", newline="", encoding="utf-8") as f:
        if not dicts:
            f.write("")
            return
        w = csv.DictWriter(f, fieldnames=list(dicts[0]))
        w.writeheader()
        w.writerows(dicts)


@dataclass(frozen=True)
class AblationRow:
    """One arm of one ablation: the variant, or the headline runs on the same tasks."""

    variant: str
    arm: str  # "headline" or the variant label
    model: str
    condition: str
    tasks: int
    runs: int
    successes: int
    rate: float
    wilson_lo: float
    wilson_hi: float
    mean_partial: float
    mean_turns: float
    mean_tool_calls: float
    limit_exceeded: int
    context_overflows: int
    mean_wall_s: float


def _arm(variant: str, arm: str, model: str, cond: str, rs: list[RunRow]) -> AblationRow:
    k = sum(r.success for r in rs)
    lo, hi = wilson(k, len(rs))
    n = len(rs)
    return AblationRow(
        variant=variant,
        arm=arm,
        model=model,
        condition=cond,
        tasks=len({r.task_id for r in rs}),
        runs=n,
        successes=k,
        rate=round(k / n, 4),
        wilson_lo=round(lo, 4),
        wilson_hi=round(hi, 4),
        mean_partial=round(sum(r.partial for r in rs) / n, 4),
        mean_turns=round(sum(r.turns for r in rs) / n, 2),
        mean_tool_calls=round(sum(r.tool_calls for r in rs) / n, 2),
        limit_exceeded=sum(r.status == "limit_exceeded" for r in rs),
        context_overflows=sum(r.context_overflow for r in rs),
        mean_wall_s=round(sum(r.wall_s for r in rs) / n, 2),
    )


def ablation_rows(rows: list[RunRow]) -> list[AblationRow]:
    """Each non-headline variant beside the headline runs of the same model, condition and
    tasks (the same seeds). Counted runs only. Pooled over runs: the arms share tasks, so
    the intervals are wide and the comparison is directional."""
    counted = [r for r in rows if r.status != "harness_error"]
    head = [r for r in counted if r.variant == "headline"]
    groups: dict[tuple[str, str, str], list[RunRow]] = defaultdict(list)
    for r in counted:
        if r.variant != "headline":
            groups[(r.variant, r.model, r.condition)].append(r)
    out: list[AblationRow] = []
    for (variant, model, cond), rs in sorted(groups.items()):
        tasks = {r.task_id for r in rs}
        base = [r for r in head if r.model == model and r.condition == cond and r.task_id in tasks]
        if base:
            out.append(_arm(variant, "headline", model, cond, base))
        out.append(_arm(variant, variant, model, cond, rs))
    return out


def ablation_markdown(rows: list[AblationRow]) -> str:
    """One table per variant, for results/ablations.md."""
    lines: list[str] = []
    for variant in sorted({r.variant for r in rows}):
        lines += [
            f"### {variant}",
            "",
            "| model | cond | arm | tasks | runs | success | rate [95% CI] | partial | turns "
            "| tool calls | hit turn limit | ctx overflow |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|",
        ]
        for r in (x for x in rows if x.variant == variant):
            lines.append(
                f"| {r.model} | {r.condition} | {r.arm} | {r.tasks} | {r.runs} | {r.successes} "
                f"| {r.rate:.0%} [{r.wilson_lo:.0%}, {r.wilson_hi:.0%}] | {r.mean_partial:.2f} "
                f"| {r.mean_turns:.1f} | {r.mean_tool_calls:.1f} | {r.limit_exceeded} "
                f"| {r.context_overflows} |"
            )
        lines.append("")
    return "\n".join(lines)
