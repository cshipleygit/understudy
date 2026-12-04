"""judge-v4 evidence: built from saved display records plus the run's trace (synthetic data)."""

from __future__ import annotations

import json
from typing import Any

from understudy.grading.evidence import build, has_note, judge_evidence, show, to_utc
from understudy.grading.judge import NO_NOTE

INC = "a" * 32


def _result(records: list[dict[str, Any]]) -> dict[str, Any]:
    return {"kind": "tool_result", "is_error": False, "content": json.dumps({"records": records})}


def _records(notes: list[tuple[str, str]]) -> dict[str, list[dict[str, Any]]]:
    return {
        "incident": [
            {
                "sys_id": INC,
                "number": "INC0000001",
                "short_description": "Portal slow",
                "parent": "PRB0000900",
                "state": "New",
                "sys_created_on": "2026-11-26 11:51:45",
            },
            {"sys_id": "b" * 32, "number": "INC0000002", "short_description": "Portal slow too"},
        ],
        "sys_journal_field": [
            {"sys_id": f"{i}" * 32, "value": text, "sys_created_on": when}
            for i, (when, text) in enumerate(notes)
        ],
        "change_request": [{"sys_id": "c" * 32, "number": "CHG0000001", "work_notes": "x"}],
    }


def test_times_show_both_zones_across_daylight_saving() -> None:
    assert to_utc("2026-11-26 11:51:45") == "2026-11-26 19:51:45"  # PST, -8
    assert to_utc("2026-04-02 23:59:48") == "2026-04-03 06:59:48"  # PDT, -7
    assert show("2026-11-26 11:51:45").endswith("= 2026-11-26 19:51:45 UTC")
    assert show("New", "1") == "New (value: 1)"
    assert show("Portal", "d" * 32) == "Portal"  # a sys_id adds nothing


def test_notes_oldest_first_task_and_other_records() -> None:
    notes = [
        ("2026-11-26 12:10:00", "Second: see PRB0000900 and KB0000099."),
        ("2026-11-26 12:00:00", "First: INC0000002 is a duplicate; CHG0000001 did it."),
    ]
    trace = [
        _result(
            [
                {
                    "number": {"display": "PRB0000900", "value": "PRB0000900"},
                    "short_description": "Demo problem",
                    "opened_at": {"display": "2026-04-02 23:59:48", "value": "2026-04-03 06:59:48"},
                }
            ]
        )
    ]
    ev = build(_records(notes), trace, INC)
    assert [n["text"][:5] for n in ev["work_notes"]] == ["First", "Secon"]
    assert ev["incident_being_investigated"]["number"] == "INC0000001"
    assert [r["number"] for r in ev["task_records"]["other_incidents"]] == ["INC0000002"]
    assert "work_notes" not in ev["task_records"]["change_request"][0]  # hidden field
    other = ev["other_records_the_run_cited_or_linked"]["problem"][0]
    assert other["opened_at"].endswith("= 2026-04-03 06:59:48 UTC")
    assert ev["cited_but_not_found"] == ["KB0000099"]


def test_raw_values_from_the_trace_or_saved_raw_records() -> None:
    ev = build(
        _records([("2026-11-26 12:00:00", "note")]),
        [],
        INC,
        raw_records={"incident": [{"sys_id": INC, "state": "1", "number": "INC0000001"}]},
    )
    assert ev["incident_being_investigated"]["state"] == "New (value: 1)"


def test_no_note_means_no_judge_call() -> None:
    ctx = {
        "judge_records": _records([("2026-11-26 12:00:00", "  ")]),
        "fixtures": {"inc": {"sys_id": INC}},
    }
    ev = judge_evidence(ctx, [])
    assert not has_note(ev)
    assert not NO_NOTE.passed and NO_NOTE.score == 0.0
