"""Failure modes for M16 (SPEC 9.5): tag every failed headline test run into one of six modes.

Rules first, then checked by reading transcripts (results/failure-modes.md says how many and
what was found). A run gets the first mode that fits:

  runtime_error     the run ended on a model/runtime error (Ollama), status `model_error`
  turn_limit        the run hit the 30-turn limit, status `limit_exceeded`
  no_attempt        the run ended without one call to the family's build/act tools
                    (`empty_first_turn` in the note when it ended on turn 1 with no output)
  not_built         it tried, but the main artifact never existed (item, rule, test; for
                    F1 no work note and no link was made)
  wrong_behaviour   the artifact exists but does the wrong thing when exercised (F3 rule
                    doesn't fire or block as asked; F4 test steps or run result wrong)
  wrong_details     built and behaves, but fields, texts, order, links or citations are
                    wrong or missing (F1: a missed or wrong link, citation or attachment)
  weak_note         F1 only: every exact check passed but the judge failed the work note
                    (judge-v4, validated 11/12 and 6/6; M16)

Usage: uv run python scripts/tag_failures.py
  (writes results/failure_modes.csv and results/failure-modes-{light,dark}.png)
"""

from __future__ import annotations

import csv
import json
from collections import Counter
from pathlib import Path
from typing import Any

from understudy.report.charts import failure_modes_pair
from understudy.variants import variant_of

REPO = Path(__file__).resolve().parents[1]
RUNS = REPO / "runs"
OUT = REPO / "results" / "failure_modes.csv"

MODES = (
    "runtime_error",
    "turn_limit",
    "no_attempt",
    "not_built",
    "wrong_behaviour",
    "wrong_details",
    "weak_note",
)
ACT_TOOLS = {
    "F1-incident": {
        "incident_update",
        "incident_add_note",
        "problem_create",
        "problem_link_incident",
        "table_create",
        "table_update",
    },
    "F2-catalog": {
        "catalog_item_build",
        "catalog_variable_set_build",
        "table_create",
        "table_update",
    },
    "F3-business-rule": {"dev_artifact_create", "dev_artifact_update"},
    "F4-atf": {"atf_test_create", "atf_step_add", "atf_step_update", "atf_suite_run"},
}
BEHAVIOUR_PREFIXES = (
    "fires_on",
    "blocks_",
    "not_on_insert",
    "other_update_untouched",
    "run_passed",
)
BEHAVIOUR_IDS = {"steps_in_order", "step_inputs"}


def _events(run_id: str) -> list[dict[str, Any]]:
    path = RUNS / f"{run_id}.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def tag(meta: dict[str, Any], events: list[dict[str, Any]]) -> tuple[str, str]:
    status = meta.get("status")
    if status == "model_error":
        return "runtime_error", str(meta.get("status_detail") or "")[:80]
    if status == "limit_exceeded":
        return "turn_limit", str(meta.get("status_detail") or "")
    family = str(meta["family"])
    calls = [e["name"] for e in events if e["kind"] == "tool_call"]
    turns = [e for e in events if e["kind"] == "turn"]
    if not any(c in ACT_TOOLS[family] for c in calls):
        if len(turns) <= 1 and not calls:
            return "no_attempt", "empty_first_turn"
        return "no_attempt", f"{len(calls)} read-only call(s)"
    checks = {c["id"]: bool(c["passed"]) for c in meta["grade"]["checks"]}
    if all(checks.values()):
        return "weak_note", f"judge score {meta['grade']['judge']['score']}"
    details = {c["id"]: str(c.get("detail", "")) for c in meta["grade"]["checks"]}
    failed = [k for k, ok in checks.items() if not ok]
    types = [k for k in checks if k.endswith("_type")]  # F2: one per variable asked for
    no_variable = bool(types) and all("found 0" in details[k] for k in types)
    built = {
        "F1-incident": checks.get("work_note", True) or checks.get("ci_set", True),
        "F2-catalog": checks.get("item_exists", True) and not no_variable,
        "F3-business-rule": checks.get("rule_exists", True) or checks.get("single_rule", False),
        "F4-atf": checks.get("test_exists", True),
    }[family]
    if not built:
        return "not_built", "|".join(failed)[:120]
    if any(k.startswith(BEHAVIOUR_PREFIXES) or k in BEHAVIOUR_IDS for k in failed):
        return "wrong_behaviour", "|".join(failed)[:120]
    return "wrong_details", "|".join(failed)[:120]


def main() -> int:
    rows: list[dict[str, Any]] = []
    runs: Counter[tuple[str, str]] = Counter()
    for path in sorted(RUNS.glob("*.meta.json")):
        meta: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        if meta.get("split") != "test" or meta.get("status") in (None, "harness_error"):
            continue
        if variant_of(meta).label != "headline" or not meta.get("grade"):
            continue
        runs[meta["model"], meta["condition"]] += 1
        # Success as graded: exact checks, plus the judge on F1 work notes (headline runs).
        if meta["grade"].get("success"):
            continue
        mode, note = tag(meta, _events(meta["run_id"]))
        rows.append(
            {
                "run_id": meta["run_id"],
                "model": meta["model"],
                "condition": meta["condition"],
                "family": meta["family"],
                "task_id": meta["task_id"],
                "status": meta["status"],
                "partial": meta["grade"]["partial"],
                "mode": mode,
                "note": note,
            }
        )
    with OUT.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    counts = Counter((r["model"], r["condition"], r["mode"]) for r in rows)
    print(f"{len(rows)} failed headline test runs -> {OUT}")
    for key in sorted(counts):
        print(" ", *key, counts[key])
    groups = [
        ("claude-opus-5-5", "CEIL", "Opus 5.5, ceiling"),
        ("gemma4:12b", "C0", "gemma4 12B, no skill"),
        ("gemma4:12b", "C1", "gemma4 12B, skill"),
        ("qwen3.5:9b", "C0", "qwen3.5 9B, no skill"),
        ("qwen3.5:9b", "C1", "qwen3.5 9B, skill"),
        ("qwen3.5:4b", "C0", "qwen3.5 4B, no skill"),
        ("qwen3.5:4b", "C1", "qwen3.5 4B, skill"),
    ]
    table = [
        (
            label,
            sum(counts[m, c, mode] for mode in MODES),
            runs[m, c],
            {mode: counts[m, c, mode] for mode in MODES},
        )
        for m, c, label in groups
    ]
    for path in failure_modes_pair(
        table,
        REPO / "results",
        title="Why held-out runs failed",
        subtitle=(
            "Failed runs by first matching mode (rules in scripts/tag_failures.py, spot-checked\n"
            "by reading transcripts). Incident work notes graded by the LLM judge."
        ),
    ):
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
