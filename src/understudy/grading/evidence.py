"""What the F1 judge sees (judge-v4), built the same way for the judge and the labeller.

The M9 judge failed two out-of-sample checks partly on its evidence (PLAN.md platform facts,
2026-11-28): it had display values only, so a note quoting a correct UTC time read as an
error; it had only the task's own records, so a note citing a record found elsewhere on the
instance couldn't be checked; and several work notes weren't marked as such. This module
rebuilds the evidence from what a run saved (its `judge_records`, display values, taken
before cleanup) and its trace (the tool results the model saw, with display and raw values),
so the 100 saved F1 test runs can be judged again without new runs.

The evidence has four parts:
- `incident_being_investigated` and `work_notes` (every note the run wrote, oldest first);
- `task_records`: the records set up for the task; completeness is judged against these;
- `other_records_the_run_cited_or_linked`: records outside the task (for example demo data)
  that the note cites or the run linked, copied from the run's own tool results; judged for
  accuracy only;
- `cited_but_not_found`: record numbers the note cites that neither source contains.

Times are shown in the instance's time zone and in UTC, so a note may use either.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast
from zoneinfo import ZoneInfo

# The PDI's system time zone, which display values use (PLAN.md platform facts, 2026-12-03:
# display minus raw is -8 h on November records and -7 h on summer ones in 100 traces).
INSTANCE_TZ = "America/Los_Angeles"
NUMBER = re.compile(r"\b(?:INC|CHG|PRB|KB)\d{7}\b")
PREFIX_TABLE = {"INC": "incident", "CHG": "change_request", "PRB": "problem", "KB": "kb_knowledge"}
_DT = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$")
_SYS_ID = re.compile(r"^[0-9a-f]{32}$")
# Bookkeeping, people and journal roll-ups: noise for the judge. `sys_*` fields are left out
# too, except when a record was created.
HIDDEN_FIELDS = frozenset(
    [
        "activity_due",
        "approval",
        "assigned_to",
        "author",
        "business_duration",
        "business_stc",
        "calendar_duration",
        "calendar_stc",
        "comments_and_work_notes",
        "company",
        "escalation",
        "flagged",
        "made_sla",
        "notify",
        "opened_by",
        "reassignment_count",
        "reopen_count",
        "requested_by",
        "resolved_by",
        "sla_due",
        "task_effective_number",
        "upon_approval",
        "upon_reject",
        "work_notes",
        "comments",
    ]
)

Pair = tuple[str, str]  # (display, raw)


def to_utc(display: str, tz: str = INSTANCE_TZ) -> str:
    local = datetime.strptime(display, "%Y-%m-%d %H:%M:%S").replace(tzinfo=ZoneInfo(tz))
    return local.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S")


def show(display: str, raw: str = "") -> str:
    """One field as the judge sees it: times in both zones, a raw value where it adds one."""
    if _DT.match(display):
        return f"{display} instance time ({INSTANCE_TZ}) = {to_utc(display)} UTC"
    if raw and raw != display and not _SYS_ID.match(raw):
        return f"{display} (value: {raw})"
    return display


def _pairs(rec: dict[str, Any]) -> dict[str, Pair]:
    out: dict[str, Pair] = {}
    for k, v in rec.items():
        if isinstance(v, dict) and ("display" in v or "value" in v):
            pair = cast(dict[str, Any], v)
            d = cast_str(pair.get("display"))
            r = cast_str(pair.get("value"))
            out[k] = (d or r, r)
        elif isinstance(v, str | int | float | bool):
            out[k] = (str(v), str(v))
    return out


def cast_str(v: Any) -> str:
    return "" if v is None else str(v)


def _walk(o: Any, out: list[dict[str, Pair]]) -> None:
    if isinstance(o, dict):
        if "number" in o or "sys_id" in o:
            out.append(_pairs(o))  # pyright: ignore[reportUnknownArgumentType]
        for v in o.values():  # pyright: ignore[reportUnknownVariableType]
            _walk(v, out)
    elif isinstance(o, list):
        for v in o:  # pyright: ignore[reportUnknownVariableType]
            _walk(v, out)


def trace_records(events: Iterable[dict[str, Any]]) -> list[dict[str, Pair]]:
    """Every record (anything with a number or sys_id) in the run's successful tool results."""
    out: list[dict[str, Pair]] = []
    for e in events:
        if e.get("kind") != "tool_result" or e.get("is_error"):
            continue
        try:
            _walk(json.loads(str(e.get("content", ""))), out)
        except ValueError:
            continue
    return out


def _merge(records: list[dict[str, Pair]], key: str) -> dict[str, dict[str, Pair]]:
    """Records by number or sys_id; later, fuller copies add fields to earlier ones."""
    out: dict[str, dict[str, Pair]] = {}
    for rec in records:
        k = rec.get(key, ("", ""))[1]
        if k:
            out.setdefault(k, {}).update(rec)
    return out


def _row(fields: dict[str, Pair]) -> dict[str, str]:
    row: dict[str, str] = {}
    for k, (d, r) in sorted(fields.items()):
        if not d.strip() or k in HIDDEN_FIELDS or (k.startswith("sys_") and k != "sys_created_on"):
            continue
        row[k] = show(d, r)
    return row


def _saved_row(rec: dict[str, Any], raw: dict[str, Pair] | None) -> dict[str, str]:
    """A saved display record, with raw values from the trace where the model fetched it."""
    fields: dict[str, Pair] = {}
    for k, v in rec.items():
        d = cast_str(v)
        seen = raw.get(k) if raw else None
        fields[k] = (d, seen[1] if seen and seen[0] == d else d)  # same value seen: add raw
    return _row(fields)


def build(
    records: dict[str, list[dict[str, Any]]],
    events: Iterable[dict[str, Any]],
    incident_sys_id: str | None,
    *,
    raw_records: dict[str, list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    seen = trace_records(events)
    by_id, by_number = _merge(seen, "sys_id"), _merge(seen, "number")
    # Saved raw rows pair with the saved display rows by sys_id (better than the trace's).
    display_by_id = {str(r.get("sys_id", "")): r for rows in records.values() for r in rows}
    for rows in (raw_records or {}).values():
        for r in rows:
            d = display_by_id.get(str(r.get("sys_id", "")))
            if d is not None:
                by_id[str(r["sys_id"])] = {
                    k: (cast_str(d.get(k)), cast_str(v)) for k, v in r.items() if k in d
                }

    notes = sorted(
        (r for r in records.get("sys_journal_field", []) if str(r.get("value", "")).strip()),
        key=lambda r: str(r.get("sys_created_on", "")),
    )
    incidents = records.get("incident", [])
    empty: dict[str, Any] = {}
    inc = next((r for r in incidents if r.get("sys_id") == incident_sys_id), empty)

    task: dict[str, list[dict[str, str]]] = {}
    for table, rows in records.items():
        if table == "sys_journal_field":
            continue
        kept = [r for r in rows if table != "incident" or r.get("sys_id") != incident_sys_id]
        if kept:
            label = "other_incidents" if table == "incident" else table
            task[label] = [_saved_row(r, by_id.get(str(r.get("sys_id", "")))) for r in kept]

    known = {str(r.get("number", "")) for rows in records.values() for r in rows}
    wanted = set(NUMBER.findall(" ".join(str(n.get("value", "")) for n in notes)))
    for field in ("parent", "parent_incident", "problem_id"):
        wanted |= set(NUMBER.findall(str(inc.get(field, ""))))
    for link in records.get("m2m_kb_task", []):
        wanted |= set(NUMBER.findall(str(link.get("kb_knowledge", ""))))
    wanted -= known

    other: dict[str, list[dict[str, str]]] = {}
    missing: list[str] = []
    for number in sorted(wanted):
        found = by_number.get(number)
        if found is None:
            missing.append(number)
            continue
        table = PREFIX_TABLE[re.sub(r"\d", "", number)]
        other.setdefault(table, []).append(_row(found))

    return {
        "incident_being_investigated": _saved_row(
            inc, by_id.get(str(inc.get("sys_id", ""))) if inc else None
        ),
        "work_notes": [
            {
                "written": show(str(n.get("sys_created_on", ""))),
                "text": str(n.get("value", "")).strip(),
            }
            for n in notes
        ],
        "task_records": task,
        "other_records_the_run_cited_or_linked": other,
        "cited_but_not_found": missing,
    }


def has_note(evidence: dict[str, Any]) -> bool:
    return bool(evidence.get("work_notes"))


def read_events(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def judge_evidence(context: dict[str, Any], events: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """The evidence for a run from its meta `context` and its trace events."""
    fixtures = cast(dict[str, dict[str, Any]], context.get("fixtures") or {})
    inc_id = (fixtures.get("inc") or {}).get("sys_id")
    return build(
        context.get("judge_records") or {},
        events,
        str(inc_id) if inc_id else None,
        raw_records=context.get("judge_records_raw"),  # saved by runs since judge-v4
    )
