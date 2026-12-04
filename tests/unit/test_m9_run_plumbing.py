"""Which test runs count, how they're reported, and the energy figure."""

import json
from pathlib import Path
from typing import Any

import pytest

from understudy.cli_ops import counted_cells
from understudy.power import PowerSampler
from understudy.report.aggregate import (
    exact_only_note,
    harness_errors,
    judge_checks,
    load_rows,
    summarise,
    unrecorded_runs,
)


def write_meta(runs: Path, run_id: str, **over: Any) -> None:
    meta: dict[str, Any] = {
        "run_id": run_id,
        "task_id": "F1-T90",
        "split": "test",
        "family": "F1-incident",
        "model": "m",
        "condition": "C0",
        "skill_sha256": None,
        "status": "completed",
        "settings": {"repeat": 1},
        "totals": {"gpu": {"wh": 1.5}},
        "context": {"judge_records": {}},
        "grade": {"success": False, "partial": 0.5, "judge": None},
    }
    meta.update(over)
    (runs / f"{run_id}.meta.json").write_text(json.dumps(meta), encoding="utf-8")


def test_only_counted_test_runs_block_a_cell(tmp_path: Path) -> None:
    write_meta(tmp_path, "a")
    write_meta(tmp_path, "b", settings={"repeat": 2}, status="harness_error", grade=None)
    write_meta(tmp_path, "c", settings={"repeat": 3}, status="limit_exceeded")
    write_meta(tmp_path, "d", settings={"repeat": 2}, split="train")
    write_meta(tmp_path, "e", settings={"repeat": 2}, condition="C1", skill_sha256="x")
    assert counted_cells(tmp_path, "m", "C0", None) == {"F1-T90": {1, 3}}
    assert counted_cells(tmp_path, "m", "C1", "x") == {"F1-T90": {2}}
    assert counted_cells(tmp_path, "m", "C1", "other") == {}


def test_report_rows_carry_split_pending_judge_and_energy(tmp_path: Path) -> None:
    write_meta(tmp_path, "a")
    write_meta(tmp_path, "b", grade={"success": True, "partial": 1.0, "judge": {"score": 1}})
    write_meta(tmp_path, "c", status="harness_error", grade=None, status_detail="ollama down")
    rows = {r.run_id: r for r in load_rows(tmp_path)}
    assert rows["a"].judge_pending and not rows["b"].judge_pending
    assert rows["a"].split == "test" and rows["a"].gpu_wh == 1.5
    (failed,) = harness_errors(tmp_path)
    assert failed.run_id == "c" and failed.detail == "ollama down"


def test_a_trace_without_a_record_is_listed(tmp_path: Path) -> None:
    lost = "20260101-000000-F1-T90-some_model_9b-C1-0a1b"
    kept = "20260101-000100-F1-T90-some_model_9b-C1-0a2c"
    other_task = "20260101-000200-F1-T91-some_model_9b-C0-0a3d"
    start = json.dumps({"kind": "start", "model": "some-model:9b"})
    (tmp_path / f"{lost}.jsonl").write_text(start + '\n{"kind": "tur', encoding="utf-8")
    (tmp_path / f"{kept}.jsonl").write_text(start, encoding="utf-8")
    (tmp_path / f"{other_task}.jsonl").write_text(start, encoding="utf-8")
    write_meta(tmp_path, kept)
    (failed,) = unrecorded_runs(tmp_path, {"F1-T90"})
    assert (failed.run_id, failed.model) == (lost, "some-model:9b")
    assert (failed.task_id, failed.condition) == ("F1-T90", "C1")


def test_power_energy_is_the_trapezoid_integral(monkeypatch: pytest.MonkeyPatch) -> None:
    sampler = PowerSampler(read=lambda: 100.0)
    clock = iter([0.0, 18.0, 36.0])
    monkeypatch.setattr("understudy.power.time.monotonic", lambda: next(clock))
    for _ in range(3):
        sampler._sample()  # pyright: ignore[reportPrivateUsage]
    assert sampler.summary() == {"wh": 1.0, "mean_w": 100.0, "samples": 3}


def test_power_without_a_reading_records_nothing() -> None:
    with PowerSampler(read=lambda: None, interval_s=0.01) as sampler:
        pass
    assert sampler.summary() is None


def test_exact_only_ignores_the_judge_and_labels_every_row(tmp_path: Path) -> None:
    passing = {"id": "a", "passed": True, "weight": 1.0}
    failing = {"id": "b", "passed": False, "weight": 3.0}
    judged = {"score": 0.0, "passed": False}
    first = {"success": False, "partial": 0.2, "checks": [passing], "judge": judged}
    second = {"success": False, "partial": 0.0, "checks": [passing, failing], "judge": None}
    write_meta(tmp_path, "a", grade=first)
    write_meta(tmp_path, "b", grade=second, settings={"repeat": 2})
    rows = {r.run_id: r for r in load_rows(tmp_path, exact_only="the note")}
    assert rows["a"].success and rows["a"].partial == 1.0
    assert not rows["b"].success and rows["b"].partial == 0.25
    assert not rows["b"].judge_pending
    (summary,) = summarise(list(rows.values()))
    assert summary.grading == rows["a"].grading == "the note"


def test_judge_checks_come_in_order_and_the_note_states_them(tmp_path: Path) -> None:
    for name, agree in (("F-oos2", 3), ("F-oos", 2), ("F", 12)):
        (tmp_path / f"{name}-agreement.json").write_text(
            json.dumps({"agree": agree, "of": 6, "needed": 5}), encoding="utf-8"
        )
    checks = judge_checks(tmp_path)
    assert [c.name for c in checks] == ["F-oos", "F-oos2"]
    assert not checks[-1].passed
    note = exact_only_note(checks)
    assert note.startswith("exact checks only")
    assert "2/6 and 3/6" in note and "needed 5" in note and "upper bound" in note


def test_a_variant_run_never_blocks_or_joins_the_headline_cell(tmp_path: Path) -> None:
    from understudy.variants import Variant

    write_meta(tmp_path, "head")
    write_meta(tmp_path, "t60", settings={"repeat": 1, "num_ctx": 32768}, limits={"max_turns": 60})
    write_meta(tmp_path, "c16", settings={"repeat": 2, "num_ctx": 16384})
    write_meta(tmp_path, "off", settings={"repeat": 3, "think": False})
    assert counted_cells(tmp_path, "m", "C0", None) == {"F1-T90": {1}}
    assert counted_cells(tmp_path, "m", "C0", None, Variant(max_turns=60)) == {"F1-T90": {1}}
    assert counted_cells(tmp_path, "m", "C0", None, Variant(num_ctx=16384)) == {"F1-T90": {2}}
    assert counted_cells(tmp_path, "m", "C0", None, Variant(think=False)) == {"F1-T90": {3}}
    assert counted_cells(tmp_path, "m", "C0", None, Variant(tool_set="full")) == {}
    assert counted_cells(tmp_path, "m", "C0", None, Variant(skill_delivery="tool")) == {}


def test_report_keeps_variants_out_of_the_headline(tmp_path: Path) -> None:
    from understudy.report.aggregate import ablation_rows

    write_meta(tmp_path, "head", totals={"turns": 30, "gpu": None}, status="limit_exceeded")
    write_meta(
        tmp_path, "t60", settings={"repeat": 1}, limits={"max_turns": 60},
        grade={"success": True, "partial": 1.0, "judge": None}, totals={"turns": 41, "gpu": None},
    )  # fmt: skip
    rows = load_rows(tmp_path)
    assert {r.variant for r in rows} == {"headline", "turns60"}
    arms = ablation_rows(rows)
    assert [(a.variant, a.arm, a.successes, a.limit_exceeded) for a in arms] == [
        ("turns60", "headline", 0, 1),
        ("turns60", "turns60", 1, 0),
    ]
    assert len(summarise([r for r in rows if r.variant == "headline"])) == 1
