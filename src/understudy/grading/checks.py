"""Deterministic check primitives and the grade of a run (SPEC §5.1, §5.2).

Graders read the PDI through `PdiClient` (never switchboard). A check either passes or
fails with a short reason; a check that can't be evaluated (bad query, PDI error) fails
with the reason recorded, so nothing is silently skipped.
"""

from __future__ import annotations

import contextlib
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from understudy.pdi.client import PdiAuthStop, PdiClient, PdiError
from understudy.tasks.fixtures import RunContext, TemplateError
from understudy.tasks.schema import (
    AtfSteps,
    AtfTestPassed,
    CapturedInUpdateSet,
    Check,
    CountEquals,
    FieldEquals,
    FieldIn,
    FieldSequence,
    RecordAbsent,
    RecordExists,
    ScriptEffect,
    SharedNewProblem,
    Task,
)

GRADE_PREFIX = "[understudy-grade]"


@dataclass(frozen=True)
class CheckResult:
    id: str
    passed: bool
    weight: float
    detail: str


@dataclass(frozen=True)
class JudgeScore:
    score: float  # 0..1
    passed: bool
    reasons: dict[str, Any]


@dataclass(frozen=True)
class Grade:
    success: bool
    partial: float
    checks: list[CheckResult]
    judge: JudgeScore | None


def _one(client: PdiClient, table: str, query: str, display: bool) -> dict[str, Any] | str:
    rows = client.query(table, query, limit=2, display=display)
    if len(rows) != 1:
        return f"expected exactly 1 record, found {len(rows)}"
    return rows[0]


def _record_exists(c: RecordExists, client: PdiClient, ctx: RunContext) -> tuple[bool, str]:
    n = client.count(c.table, ctx.fill(c.query))
    return n >= 1, f"{n} matching"


def _record_absent(c: RecordAbsent, client: PdiClient, ctx: RunContext) -> tuple[bool, str]:
    n = client.count(c.table, ctx.fill(c.query))
    return n == 0, f"{n} matching"


def _field_equals(c: FieldEquals, client: PdiClient, ctx: RunContext) -> tuple[bool, str]:
    row = _one(client, c.table, ctx.fill(c.query), c.display)
    if isinstance(row, str):
        return False, row
    got = str(row.get(c.field, ""))
    want = ctx.fill(c.value)
    return got == want, f"{c.field}={got!r}, want {want!r}"


def _field_in(c: FieldIn, client: PdiClient, ctx: RunContext) -> tuple[bool, str]:
    row = _one(client, c.table, ctx.fill(c.query), c.display)
    if isinstance(row, str):
        return False, row
    got = str(row.get(c.field, ""))
    allowed = [ctx.fill(v) for v in c.values]
    return got in allowed, f"{c.field}={got!r}, allowed {allowed}"


def _count_equals(c: CountEquals, client: PdiClient, ctx: RunContext) -> tuple[bool, str]:
    n = client.count(c.table, ctx.fill(c.query))
    return n == c.count, f"{n} matching, want {c.count}"


def _marked(values: dict[str, Any]) -> tuple[str, str] | None:
    """The field that carries the grader prefix (it finds the record again)."""
    return next(
        ((k, v) for k, v in values.items() if isinstance(v, str) and GRADE_PREFIX in v), None
    )


def _effect_problems(c: ScriptEffect, client: PdiClient, ctx: RunContext, sys_id: str) -> str:
    problems: list[str] = []
    after = client.get(c.table, sys_id)
    wrong = {
        k: str(after.get(k, ""))
        for k, v in c.expect.items()
        if str(after.get(k, "")) != ctx.fill(v)
    }
    if wrong:
        problems.append(f"mismatch: {wrong}")
    if c.note_contains is not None or c.notes is not None:
        notes = [
            str(r.get("value", ""))
            for r in client.query(
                "sys_journal_field",
                f"element_id={sys_id}^element=work_notes",
                fields=["value"],
                limit=50,
            )
        ]
        if c.notes is not None and len(notes) != c.notes:
            problems.append(f"{len(notes)} work note(s), want {c.notes}")
        if c.note_contains is not None:
            want = ctx.fill(c.note_contains)
            if not any(want in n for n in notes):
                problems.append(f"no work note containing {want!r}")
    return "; ".join(problems)


def _script_effect(
    c: ScriptEffect, client: PdiClient, ctx: RunContext, sleep: Callable[[float], None]
) -> tuple[bool, str]:
    insert = ctx.fill_any(c.insert)
    marked = _marked(insert)
    if marked is None:
        return False, f"grader insert must carry {GRADE_PREFIX} in a text field"
    update = ctx.fill_any(c.update) if c.update is not None else None
    sys_id: str | None = None
    try:
        try:
            sys_id = str(client.create(c.table, insert)["sys_id"])
        except PdiError as exc:
            if exc.status != 403:
                raise
            if not (c.refused and update is None):
                return False, "insert refused (HTTP 403)"
            left = client.count(c.table, f"{marked[0]}={marked[1]}")
            if left:
                return False, f"insert refused, but {left} record(s) saved"
            return True, "insert refused, nothing saved"
        if c.refused and update is None:
            return False, "insert was saved, want it refused"
        if update is not None:
            try:
                client.update(c.table, sys_id, update)
            except PdiError as exc:
                if exc.status != 403:
                    raise
                if not c.refused:
                    return False, "update refused (HTTP 403)"
            else:
                if c.refused:
                    return False, "update was saved, want it refused"
        if c.settle_s:
            sleep(c.settle_s)
        problems = _effect_problems(c, client, ctx, sys_id)
        waited = 0
        while problems and waited < c.wait_s:
            sleep(1.0)
            waited += 1
            problems = _effect_problems(c, client, ctx, sys_id)
        if problems:
            return False, problems
        return True, "refused, record unchanged" if c.refused else "all expected effects present"
    finally:
        if sys_id is not None:
            # A rule may abort deletes: cleanup removes the record once the rules are gone.
            with contextlib.suppress(PdiError):
                client.delete(c.table, sys_id)


def _shared_new_problem(
    c: SharedNewProblem, client: PdiClient, ctx: RunContext
) -> tuple[bool, str]:
    parents: list[str] = []
    for inc in c.incidents:
        sys_id = ctx.fill(inc)
        row = client.get("incident", sys_id)
        parents.append(str(row.get("parent", "")))
    distinct = set(parents)
    if "" in distinct:
        return False, f"{parents.count('')} of {len(parents)} incidents have no parent problem"
    if len(distinct) != 1:
        return False, f"incidents point at {len(distinct)} different parents"
    (parent,) = distinct
    if parent in {ctx.fill(p) for p in c.not_problems}:
        return False, "linked to a problem that already existed, not a new one"
    if client.count("problem", f"sys_id={parent}") != 1:
        return False, "the shared parent is not a problem"
    return True, "all incidents share one new problem"


def _field_sequence(c: FieldSequence, client: PdiClient, ctx: RunContext) -> tuple[bool, str]:
    query = f"{ctx.fill(c.query)}^ORDERBY{c.order_by}"
    rows = client.query(c.table, query, fields=[c.field, c.order_by], limit=200)
    got = [str(r.get(c.field, "")) for r in rows]
    want = [ctx.fill(v) for v in c.values]
    return got == want, f"{c.field} in order: {got}, want {want}"


def _captured_in_update_set(
    c: CapturedInUpdateSet, client: PdiClient, ctx: RunContext
) -> tuple[bool, str]:
    rows = client.query(c.table, ctx.fill(c.query), fields=["sys_id"], limit=200)
    if not rows:
        return False, "no matching records"
    missing = [
        r["sys_id"]
        for r in rows
        if client.count("sys_update_xml", f"nameENDSWITH_{r['sys_id']}^update_set.is_default=false")
        == 0
    ]
    if missing:
        return False, f"{len(missing)} of {len(rows)} records not in a non-default update set"
    return True, f"all {len(rows)} records in a non-default update set"


_STEP_REF = re.compile(r"step:(\d+)(?:\.([a-z_]+))?")
ENCODED_INPUTS = frozenset({"field_values"})  # template values and conditions


@dataclass(frozen=True)
class _AtfStepRow:
    sys_id: str
    config: str
    updated: str
    inputs: dict[str, str]  # element → stored value (a non-empty data pill wins)
    values_updated: str


def _atf_steps_of(client: PdiClient, test_id: str, active_only: bool) -> list[_AtfStepRow]:
    """A test's steps in order, with config names and input values (read like the runner:
    `sys_variable_value` rows, replaced by a non-empty `sys_element_mapping` value)."""
    query = f"test={test_id}" + ("^active=true" if active_only else "") + "^ORDERBYorder"
    rows = client.query(
        "sys_atf_step", query, fields=["sys_id", "step_config", "order", "sys_updated_on"]
    )
    configs: dict[str, str] = {}
    elements: dict[str, str] = {}
    out: list[_AtfStepRow] = []
    for r in rows:
        cfg = str(r.get("step_config", ""))
        if cfg not in configs:
            configs[cfg] = str(client.get("sys_atf_step_config", cfg).get("name", ""))
        inputs: dict[str, str] = {}
        latest = ""
        for v in client.query(
            "sys_variable_value",
            f"document=sys_atf_step^document_key={r['sys_id']}",
            fields=["variable", "value", "sys_updated_on"],
        ):
            var = str(v.get("variable", ""))
            if var not in elements:
                elements[var] = str(client.get("atf_input_variable", var).get("element", ""))
            inputs[elements[var]] = str(v.get("value", ""))
            latest = max(latest, str(v.get("sys_updated_on", "")))
        for m in client.query(
            "sys_element_mapping", f"id={r['sys_id']}", fields=["field", "value"]
        ):
            if m.get("value"):
                inputs[str(m.get("field", ""))] = str(m["value"])
        out.append(
            _AtfStepRow(r["sys_id"], configs[cfg], str(r.get("sys_updated_on", "")), inputs, latest)
        )
    return out


def _terms(encoded: str) -> set[str]:
    return {t.strip() for t in encoded.split("^") if t.strip() and t.strip() != "EQ"}


def _atf_steps(c: AtfSteps, client: PdiClient, ctx: RunContext) -> tuple[bool, str]:
    test = _one(client, "sys_atf_test", ctx.fill(c.test), display=False)
    if isinstance(test, str):
        return False, f"test: {test}"
    steps = _atf_steps_of(client, test["sys_id"], active_only=True)
    got = [s.config for s in steps]
    want = [s.config for s in c.steps]
    if got != want:
        return False, f"active steps in order: {got}, want {want}"
    if c.configs_only:
        return True, f"steps in order: {got}"

    def ref(m: re.Match[str]) -> str:
        n = int(m.group(1))
        if not 1 <= n <= len(steps):
            raise ValueError(f"step:{n} is out of range")
        return f"{{{{step['{steps[n - 1].sys_id}'].{m.group(2) or 'record_id'}}}}}"

    problems: list[str] = []
    for i, (exp, row) in enumerate(zip(c.steps, steps, strict=True), start=1):
        for element, raw in exp.inputs.items():
            want_v = _STEP_REF.sub(ref, ctx.fill(raw))
            have = row.inputs.get(element, "")
            if element in ENCODED_INPUTS:
                have_terms = _terms(have)
                missing = {
                    t
                    for t in _terms(want_v)
                    if not (
                        t in have_terms
                        or (t.endswith("=*") and any(h.startswith(t[:-1]) for h in have_terms))
                    )
                }
                if missing:
                    problems.append(f"step {i} {element} lacks {sorted(missing)}")
            elif have != want_v:
                problems.append(f"step {i} {element} = {have!r}, want {want_v!r}")
    if problems:
        return False, "; ".join(problems)
    return True, f"{len(steps)} steps with the expected inputs"


def _atf_test_passed(c: AtfTestPassed, client: PdiClient, ctx: RunContext) -> tuple[bool, str]:
    test = _one(client, "sys_atf_test", ctx.fill(c.test), display=False)
    if isinstance(test, str):
        return False, f"test: {test}"
    results = client.query(
        "sys_atf_test_result",
        f"test={test['sys_id']}^ORDERBYDESCsys_created_on",
        fields=["sys_id", "status", "sys_created_on"],
        limit=1,
    )
    if not results:
        return False, "the test was never run"
    newest = results[0]
    if newest.get("status") != "success":
        return False, f"newest run: {newest.get('status')}"
    edits = [str(test.get("sys_updated_on", ""))]
    for s in _atf_steps_of(client, test["sys_id"], active_only=False):
        edits += [s.updated, s.values_updated]
    last_edit = max(edits)
    if last_edit > str(newest.get("sys_created_on", "")):
        return False, "newest run passed, but the test was changed after it"
    return True, "newest run passed, and the test is unchanged since"


def evaluate(
    check: Check,
    client: PdiClient,
    ctx: RunContext,
    sleep: Callable[[float], None] = time.sleep,
) -> CheckResult:
    try:
        match check:
            case RecordExists():
                ok, detail = _record_exists(check, client, ctx)
            case RecordAbsent():
                ok, detail = _record_absent(check, client, ctx)
            case FieldEquals():
                ok, detail = _field_equals(check, client, ctx)
            case FieldIn():
                ok, detail = _field_in(check, client, ctx)
            case CountEquals():
                ok, detail = _count_equals(check, client, ctx)
            case ScriptEffect():
                ok, detail = _script_effect(check, client, ctx, sleep)
            case SharedNewProblem():
                ok, detail = _shared_new_problem(check, client, ctx)
            case FieldSequence():
                ok, detail = _field_sequence(check, client, ctx)
            case CapturedInUpdateSet():
                ok, detail = _captured_in_update_set(check, client, ctx)
            case AtfSteps():
                ok, detail = _atf_steps(check, client, ctx)
            case AtfTestPassed():
                ok, detail = _atf_test_passed(check, client, ctx)
    except PdiAuthStop:
        raise  # never swallowed: the run must stop
    except (PdiError, TemplateError, ValueError, KeyError) as exc:
        ok, detail = False, f"could not evaluate: {exc}"
    return CheckResult(check.id, ok, check.weight, detail)


def grade(
    task: Task,
    client: PdiClient,
    ctx: RunContext,
    judge: JudgeScore | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> Grade:
    """success = every check passes and (if judged) the judge passes; partial is weighted."""
    results = [evaluate(c, client, ctx, sleep) for c in task.checks]
    total = sum(r.weight for r in results)
    earned = sum(r.weight for r in results if r.passed)
    if task.judge is not None:
        total += task.judge.weight
        if judge is not None:
            earned += task.judge.weight * judge.score
    success = all(r.passed for r in results) and (
        task.judge is None or (judge is not None and judge.passed)
    )
    return Grade(success, round(earned / total, 4) if total else 0.0, results, judge)
