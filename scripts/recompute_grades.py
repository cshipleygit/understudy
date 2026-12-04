"""Recompute stored grades after checks were removed from a task (e.g. SPEC 1.5).

For every graded run of the family: keep only the stored check results whose ids still
exist in the task, then recompute `success` and `partial` with the task's current weights
and the stored judge score. It never re-runs a check, never adds one, and never touches
the PDI or the API. Each changed run records what was dropped under `grade.recomputed`.

Usage: uv run python scripts/recompute_grades.py F1-incident
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from understudy.tasks.loader import load_tasks

REPO = Path(__file__).resolve().parents[1]


def main(family: str) -> None:
    tasks = {t.id: t for t in load_tasks(REPO / "tasks", role="grader", family=family)}
    changed = 0
    for path in sorted((REPO / "runs").glob("*.meta.json")):
        meta: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        task = tasks.get(meta.get("task_id", ""))
        grade = meta.get("grade")
        if task is None or not grade:
            continue
        current = {c.id: c.weight for c in task.checks}
        kept = [c for c in grade["checks"] if c["id"] in current]
        dropped = [c["id"] for c in grade["checks"] if c["id"] not in current]
        if not dropped:
            continue
        for c in kept:
            c["weight"] = current[c["id"]]
        judge = grade.get("judge")
        total = sum(c["weight"] for c in kept)
        earned = sum(c["weight"] for c in kept if c["passed"])
        judge_ok = True
        if task.judge is not None:
            total += task.judge.weight
            if judge:
                earned += task.judge.weight * float(judge["score"])
                judge_ok = bool(judge["passed"])
            else:
                judge_ok = False
        before = (grade["success"], grade["partial"])
        grade["checks"] = kept
        grade["success"] = all(c["passed"] for c in kept) and judge_ok
        grade["partial"] = round(earned / total, 4) if total else 0.0
        grade["recomputed"] = {"dropped_checks": dropped, "before": list(before)}
        path.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
        changed += 1
        print(
            f"{meta['run_id']}: dropped {dropped}; success {before[0]} -> {grade['success']}, "
            f"partial {before[1]} -> {grade['partial']}"
        )
    print(f"{changed} run(s) recomputed")


if __name__ == "__main__":
    main(sys.argv[1])
