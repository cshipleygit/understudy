"""Distiller input selection, compaction and validation (no API calls)."""

import json
from pathlib import Path
from typing import Any

from tests.unit.test_tasks_and_checks import task_dict, write_tasks
from understudy.distill.distiller import (
    build_prompt,
    collect,
    compact,
    strip_fences,
    validate,
)

TEACHER = "claude-opus-5-5"
GUIDE = "Investigation guide (service desk policy):\n- Find the CI."


def run(
    runs: Path,
    run_id: str,
    task: str,
    split: str,
    role: str = "teacher",
    model: str = TEACHER,
    success: bool = True,
) -> None:
    meta = {
        "run_id": run_id,
        "task_id": task,
        "split": split,
        "family": "F1-incident",
        "model": model,
        "role": role,
        "grade": {
            "success": success,
            "partial": 1.0 if success else 0.5,
            "checks": [{"id": "ci_set", "passed": success}],
        },
    }
    (runs / f"{run_id}.meta.json").write_text(json.dumps(meta), encoding="utf-8")
    events: list[dict[str, Any]] = [
        {"kind": "start", "prompt": f"Incident INC1 was just logged ({task}).\n\n{GUIDE}"},
        {
            "kind": "turn",
            "n": 1,
            "thinking": "Read it first.",
            "text": "",
            "tool_calls": [{"name": "incident_get", "arguments": {"id": "INC1"}}],
        },
        {"kind": "tool_result", "name": "incident_get", "is_error": False, "content": "x" * 2000},
        {"kind": "turn", "n": 2, "thinking": "", "text": "Done.", "tool_calls": []},
    ]
    (runs / f"{run_id}.jsonl").write_text(
        "\n".join(json.dumps(e) for e in events), encoding="utf-8"
    )


def setup(tmp_path: Path) -> tuple[Path, Path]:
    tasks, runs = tmp_path / "tasks", tmp_path / "runs"
    runs.mkdir()
    write_tasks(
        tasks,
        [task_dict("F1-T01", "train"), task_dict("F1-T02", "train"), task_dict("F1-T05", "test")],
        {"train": ["F1-T01", "F1-T02"], "test": ["F1-T05"]},
    )
    return tasks, runs


def test_collect_takes_only_teacher_train_traces(tmp_path: Path) -> None:
    tasks, runs = setup(tmp_path)
    run(runs, "a", "F1-T01", "train")
    run(runs, "b", "F1-T05", "test")  # a teacher on a test task: must never be used
    run(runs, "c", "F1-T05", "train")  # mislabelled split: the loader still refuses it
    run(runs, "d", "F1-T01", "train", role="student", model="gemma4:12b")
    run(runs, "e", "F1-T02", "train", success=False)
    picked = [t.run_id for t in collect(runs, tasks, "F1-incident", TEACHER)]
    assert picked == ["a", "e"]  # successes first, then failed ones


def test_compact_and_prompt(tmp_path: Path) -> None:
    tasks, runs = setup(tmp_path)
    run(runs, "a", "F1-T01", "train")
    traces = collect(runs, tasks, "F1-incident", TEACHER)
    text = compact(traces[0], 1)
    assert 'call incident_get({"id": "INC1"})' in text
    assert "Turn 1 thinking: Read it first." in text
    assert len(text) < 1500  # the 2,000-char tool result was shortened
    prompt = build_prompt(traces, "incident-investigation", 1500)
    assert "name: incident-investigation" in prompt
    assert GUIDE.splitlines()[1] in prompt
    assert "F1-T05" not in prompt


GOOD = """---
name: incident-investigation
description: Investigate a new incident and link what helps resolve it.
---
# Investigation
## When to use it
x
## Tool-call order
x
## Required fields and their valid values
x
## Common errors and how to recover
x
## Final checklist
x
"""


def test_validate_accepts_a_good_skill_and_names_problems() -> None:
    assert validate(GOOD, "incident-investigation") == []
    assert validate(
        GOOD.replace("name: incident-investigation", "name: Claude_Skill"), "incident-investigation"
    )
    assert (
        "missing sections"
        in validate(GOOD.replace("## Final checklist", "## End"), "incident-investigation")[0]
    )
    swapped = (
        GOOD.replace("## When to use it", "## TMP")
        .replace("## Final checklist", "## When to use it")
        .replace("## TMP", "## Final checklist")
    )
    assert validate(swapped, "incident-investigation") == ["sections are out of order"]
    assert validate("no frontmatter", "x") == ["no YAML frontmatter"]
    assert strip_fences("```markdown\n" + GOOD + "```") == GOOD.strip()
