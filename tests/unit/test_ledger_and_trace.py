import json
from pathlib import Path

import pytest

from understudy.ledger import BudgetError, Ledger, cost_usd
from understudy.models.base import Usage
from understudy.trace import REDACTED, Redactor, RunMeta, TraceWriter


def test_cost_uses_each_token_class_price() -> None:
    u = Usage(
        input_tokens=1_000_000,
        cache_read_tokens=1_000_000,
        cache_write_tokens=1_000_000,
        output_tokens=1_000_000,
    )
    assert cost_usd("claude-opus-5-5", u) == pytest.approx(4.00 + 0.20 + 5.00 + 20.00)
    assert cost_usd("claude-sonnet-5-5", u) == pytest.approx(2.00 + 0.10 + 2.50 + 10.00)


def test_unknown_model_has_no_price() -> None:
    with pytest.raises(BudgetError, match="no price"):
        cost_usd("claude-mystery", Usage(input_tokens=1))


def test_run_start_refused_when_worst_case_passes_the_cap(tmp_path: Path) -> None:
    path = tmp_path / "l.jsonl"
    path.write_text(json.dumps({"usd": 48.80}) + "\n")
    Ledger(path, total_cap=50.0, per_run_cap=1.0).check_run_start()  # 49.80 fits
    with pytest.raises(BudgetError, match="cap"):
        Ledger(path, total_cap=50.0, per_run_cap=1.50).check_run_start()  # 50.30 doesn't


def test_record_appends_and_warns(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "l.jsonl", warn_at=0.0001)
    usd = ledger.record("r", "claude-opus-5-5", Usage(input_tokens=1000, output_tokens=100), 0.0)
    assert usd == pytest.approx(0.004 + 0.002)
    assert ledger.spent() == pytest.approx(usd)
    assert ledger.warning() is not None


def test_redactor_reaches_into_nested_values() -> None:
    r = Redactor(["s3cr3tvalue", "abc"])  # too-short secrets are ignored
    out = r.any({"a": ["x s3cr3tvalue y", {"b": "s3cr3tvalue"}], "abc": 1})
    assert out == {"a": [f"x {REDACTED} y", {"b": REDACTED}], "abc": 1}


def test_trace_writer_redacts_events_and_meta(tmp_path: Path) -> None:
    w = TraceWriter(tmp_path, "run1", Redactor(["s3cr3tvalue"]))
    w.event("turn", text="token s3cr3tvalue")
    w.write_meta(
        RunMeta(
            run_id="run1",
            task_id="t",
            split="train",
            family="F1",
            model="m",
            role="smoke",
            condition="C0",
            system_prompt_sha256="x",
            tool_subset=[],
            tool_subset_sha256="y",
            tool_server="mock",
            started_at=0.0,
            settings={"note": "s3cr3tvalue"},
        )
    )
    assert "s3cr3tvalue" not in w.events_path.read_text()
    assert "s3cr3tvalue" not in w.meta_path.read_text()
    assert json.loads(w.events_path.read_text())["seq"] == 1
