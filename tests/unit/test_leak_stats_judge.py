"""Leakcheck, statistics and the judge (fake client, no spend)."""

import json
from pathlib import Path
from typing import Any

import pytest
from anthropic.types import Message

from understudy.distill.leakcheck import scan
from understudy.grading.judge import Judge, score_from
from understudy.ledger import Ledger
from understudy.report.aggregate import RunRow, paired_bootstrap, skill_effect, summarise, wilson
from understudy.tasks.schema import Task

CHECK = [{"id": "c", "type": "record_exists", "table": "incident", "query": "x=1"}]


def mk(task_id: str, split: str, prompt: str, answer: dict[str, Any] | None = None) -> Task:
    return Task.model_validate(
        {
            "id": task_id,
            "family": "F1-incident",
            "split": split,
            "prompt": prompt,
            "checks": CHECK,
            "answer_key": answer or {},
        }
    )


TRAIN = mk(
    "F1-T01",
    "train",
    "Triage the new incident about the broken printer on floor three today.",
    {"group": "Hardware"},
)
TEST = mk(
    "F1-T05",
    "test",
    "A caller from the Zephyr Harbor office reports that payroll exports fail every Friday night.",
    {"group": "Payroll Systems", "category": "software", "priority": "2"},
)


def test_leakcheck_catches_test_spans_and_values() -> None:
    skill = (
        "Steps: read the incident. Example: a caller from the Zephyr Harbor office reports that "
        "payroll exports fail. Route to Payroll Systems."
    )
    hits = scan(skill, [TEST], [TRAIN])
    kinds = {(h.kind, h.text) for h in hits}
    assert ("value", "payroll systems") in kinds
    assert any(k == "span" for k, _ in kinds)


def test_leakcheck_ignores_shared_short_and_public_values() -> None:
    skill = "Read the incident, set category to software and priority 2, then assign a group."
    # 'software' appears in no train task, so it is flagged unless listed as public vocabulary.
    assert [h.text for h in scan(skill, [TEST], [TRAIN])] == ["software"]
    assert scan(skill, [TEST], [TRAIN], public=frozenset({"software"})) == []


def test_wilson_matches_known_values() -> None:
    lo, hi = wilson(5, 10)
    assert lo == pytest.approx(0.2366, abs=1e-4) and hi == pytest.approx(0.7634, abs=1e-4)
    assert wilson(0, 0) == (0.0, 1.0)


def test_paired_bootstrap_is_deterministic_and_centred() -> None:
    a = paired_bootstrap([0.5, 0.5, 0.5])
    assert a == (0.5, 0.5, 0.5)
    b1 = paired_bootstrap([0.0, 1.0, 0.0, 1.0])
    assert b1 == paired_bootstrap([0.0, 1.0, 0.0, 1.0])
    assert b1[1] <= 0.5 <= b1[2]


def row(model: str, cond: str, task: str, ok: bool, status: str = "completed") -> RunRow:
    return RunRow(
        "r",
        model,
        cond,
        "F1",
        task,
        status,
        ok,
        1.0 if ok else 0.0,
        3,
        2,
        0,
        100,
        10,
        0.0,
        5.0,
        False,
    )


def test_summary_weighs_tasks_equally_and_drops_harness_errors() -> None:
    rows = [
        row("m", "C0", "t1", True),
        row("m", "C0", "t1", True),
        row("m", "C0", "t1", True),
        row("m", "C0", "t2", False),
        row("m", "C0", "t2", True, status="harness_error"),  # not counted
    ]
    (s,) = summarise(rows)
    assert s.runs == 4 and s.tasks == 2
    assert s.rate == pytest.approx(0.5)  # (1.0 + 0.0) / 2, not 3/4


def test_skill_effect_pairs_by_task() -> None:
    rows = [
        row("m", "C0", "t1", False),
        row("m", "C1", "t1", True),
        row("m", "C0", "t2", True),
        row("m", "C1", "t2", True),
    ]
    mean, _lo, _hi, n = skill_effect(rows, "m")
    assert n == 2 and mean == pytest.approx(0.5)


# ---------------------------------------------------------------- judge


class FakeMessages:
    def __init__(self, criteria: list[dict[str, Any]]) -> None:
        self.criteria = criteria
        self.calls: list[dict[str, Any]] = []

    def create(self, **kw: Any) -> Message:
        self.calls.append(kw)
        return Message.model_validate(
            {
                "id": "m",
                "type": "message",
                "role": "assistant",
                "model": "claude-sonnet-5-5",
                "content": [{"type": "text", "text": json.dumps({"criteria": self.criteria})}],
                "stop_reason": "end_turn",
                "stop_sequence": None,
                "usage": {"input_tokens": 1000, "output_tokens": 100},
            }
        )


class FakeAnthropic:
    def __init__(self, criteria: list[dict[str, Any]]) -> None:
        self.messages = FakeMessages(criteria)


def test_judge_scores_caches_and_records_spend(tmp_path: Path) -> None:
    fake = FakeAnthropic(
        [{"name": "a", "score": 2, "reason": "r"}, {"name": "b", "score": 1, "reason": "r"}]
    )
    ledger = Ledger(tmp_path / "l.jsonl")
    judge = Judge(ledger=ledger, cache_dir=tmp_path / "cache", client=fake)  # type: ignore[arg-type]
    args: dict[str, Any] = {
        "run_id": "r1",
        "rubric": "a; b",
        "task_prompt": "t",
        "records": {"incident": []},
        "output": "done",
        "threshold": 0.7,
    }
    first = judge.score(**args)
    second = judge.score(**args)
    assert first == second and first.score == pytest.approx(0.75) and first.passed
    assert len(fake.messages.calls) == 1  # second answer came from the cache
    req = fake.messages.calls[0]
    assert req["model"] == "claude-sonnet-5-5"
    assert req["output_config"]["format"]["type"] == "json_schema"
    assert "gemma" not in req["messages"][0]["content"]  # blinded: no model names in
    assert ledger.spent() == pytest.approx((1000 * 2 + 100 * 10) / 1e6)


def test_score_from_handles_empty() -> None:
    assert not score_from([], 0.5).passed


def test_gate_criteria_fail_the_note_outright() -> None:
    crit = [
        {"name": "accuracy_gate", "score": 2, "reason": ""},
        {"name": "a", "score": 2, "reason": ""},
        {"name": "b", "score": 1, "reason": ""},
        {"name": "c", "score": 1, "reason": ""},
    ]
    ok = score_from(crit, 0.65)
    assert ok.passed and ok.score == pytest.approx(4 / 6, abs=1e-4)
    crit[0]["score"] = 1
    bad = score_from(crit, 0.65)
    assert not bad.passed and bad.score == 0.0 and bad.reasons["gate_failed"] is True
