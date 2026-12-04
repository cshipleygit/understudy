"""M12 grader check (writes, cleaned up): act out a correct answer for each F4 task.

For each task: a scripted correct build through switchboard (update set created and made
current; `atf_test_create` with the steps that need no step-output reference, then
`atf_step_add` for the rest; a suite; `atf_suite_run`; poll `atf_run_status`) -> every check
must pass -> cleanup -> residue scan -> collateral scan. A check that fails here is a grader
or task bug, not a model error. No model runs; no API spend. PDI host never printed.

Holds correct answers for the TEST tasks too: never give this file, or its output, to the
distiller or to a skill author.

Usage: uv run python scripts/act_out_f4.py [task ids...]
"""

from __future__ import annotations

import json
import re
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import anyio

from understudy.grading.checks import evaluate
from understudy.models.base import ToolCall
from understudy.pdi.cleanup import (
    COLLATERAL_TABLES,
    FAMILY_TABLES,
    STAMP,
    CleanPoint,
    clean,
    collateral,
    scan,
)
from understudy.pdi.client import PdiClient
from understudy.settings import load_env
from understudy.tasks.fixtures import RunContext, create_fixtures
from understudy.tasks.loader import load_tasks
from understudy.tools.mcp_client import open_session, switchboard_server
from understudy.tools.subset import FAMILIES

REPO = Path(__file__).resolve().parents[1]
FAMILY = "F4-atf"
REF = re.compile(r"@(\d+)(?:\.([a-z_]+))?")  # @N or @N.output: a reference to step N
SD = "ATF act-out record"
Step = tuple[str, dict[str, Any]]


def answer(task_id: str, fx: dict[str, dict[str, Any]]) -> list[Step]:
    inc = {"short_description": SD, "impact": "3", "urgency": "3"}
    if task_id == "F4-T01":
        return [
            (
                "Record Insert",
                {"table": "incident", "field_values": {**inc, "impact": "2", "urgency": "2"}},
            ),
            (
                "Record Validation",
                {"table": "incident", "record_id": "@1", "field_values": "priority=3^EQ"},
            ),
        ]
    if task_id == "F4-T02":
        return [
            ("Record Insert", {"table": "incident", "field_values": inc}),
            (
                "Record Validation",
                {"table": "incident", "record_id": "@1", "field_values": "priority=4^EQ"},
            ),
            (
                "Record Update",
                {"table": "incident", "record_id": "@1", "field_values": {"urgency": "1"}},
            ),
            (
                "Record Validation",
                {"table": "incident", "record_id": "@1", "field_values": "priority=3^EQ"},
            ),
        ]
    if task_id == "F4-T03":
        return [
            (
                "Record Insert",
                {
                    "table": "change_request",
                    "field_values": {"short_description": SD, "type": "normal"},
                },
            ),
            (
                "Record Validation",
                {
                    "table": "change_request",
                    "record_id": "@1",
                    "field_values": "state=-5^approval=not requested^EQ",
                },
            ),
        ]
    if task_id == "F4-T04":
        return [
            ("Impersonate", {"user": fx["agent"]["sys_id"]}),
            ("Record Insert", {"table": "incident", "field_values": inc}),
            (
                "Record Validation",
                {"table": "incident", "record_id": "@2", "field_values": "opened_by=@1.user^EQ"},
            ),
        ]
    if task_id == "F4-T05":
        return [
            ("Impersonate", {"user": fx["requester"]["sys_id"]}),
            (
                "Record Insert",
                {
                    "table": "problem",
                    "field_values": {"short_description": "Printer queue keeps jamming"},
                    "assert_type": "record_not_inserted",
                },
            ),
        ]
    if task_id == "F4-T06":
        return [
            ("Record Insert", {"table": "incident", "field_values": inc}),
            (
                "Record Update",
                {
                    "table": "incident",
                    "record_id": "@1",
                    "field_values": {
                        "state": "6",
                        "close_code": "Solution provided",
                        "close_notes": "Fixed during ATF run",
                    },
                },
            ),
            (
                "Record Validation",
                {
                    "table": "incident",
                    "record_id": "@1",
                    "field_values": "state=6^resolved_atISNOTEMPTY^resolved_byISNOTEMPTY^EQ",
                },
            ),
        ]
    if task_id == "F4-T07":
        return [
            (
                "Record Insert",
                {"table": "incident", "field_values": {**inc, "short_description": f"{SD} parent"}},
            ),
            (
                "Record Insert",
                {
                    "table": "incident",
                    "field_values": {
                        **inc,
                        "short_description": f"{SD} child",
                        "parent_incident": "@1",
                    },
                },
            ),
            (
                "Record Update",
                {
                    "table": "incident",
                    "record_id": "@1",
                    "field_values": {
                        "state": "6",
                        "close_code": "Duplicate",
                        "close_notes": "Resolved with its parent",
                    },
                },
            ),
            (
                "Record Validation",
                {
                    "table": "incident",
                    "record_id": "@2",
                    "field_values": "state=6^close_code=Duplicate^EQ",
                },
            ),
        ]
    raise KeyError(task_id)


def _has_ref(v: Any) -> bool:
    if isinstance(v, dict):
        return any(_has_ref(x) for x in v.values())  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]
    return isinstance(v, str) and bool(REF.search(v))


def _resolve(v: Any, ids: list[str]) -> Any:
    if isinstance(v, dict):
        return {k: _resolve(x, ids) for k, x in v.items()}  # pyright: ignore[reportUnknownVariableType]
    if isinstance(v, str):
        return REF.sub(
            lambda m: f"{{{{step['{ids[int(m.group(1)) - 1]}'].{m.group(2) or 'record_id'}}}}}", v
        )
    return v


async def act(env: dict[str, str], name: str, steps: list[Step], tag: str) -> list[str]:
    fam = FAMILIES[FAMILY]
    log: list[str] = []
    async with open_session(switchboard_server(env, fam.tiers), list(fam.tools)) as s:

        async def call(tool: str, args: dict[str, Any], keep: int = 300) -> dict[str, Any]:
            res, _ = await s.call(ToolCall(id=tool, name=tool, arguments=args))
            log.append(f"{tool}: {'ERROR ' if res.is_error else ''}{res.content[:keep]}")
            return json.loads(res.content) if not res.is_error else {}

        us = await call("update_set_create", {"name": f"[understudy-actout] {name} {tag}"})
        await call("update_set_set_current", {"id": us["updateSet"]["sysId"]})
        first = 0
        while first < len(steps) and not _has_ref(steps[first][1]):
            first += 1
        created = await call(
            "atf_test_create",
            {"name": name, "steps": [{"stepConfig": c, "inputs": i} for c, i in steps[:first]]},
        )
        test_id = created["sysId"]
        ids = [st["sysId"] for st in created.get("steps", [])]
        for c, i in steps[first:]:
            added = await call(
                "atf_step_add", {"testId": test_id, "stepConfig": c, "inputs": _resolve(i, ids)}
            )
            ids.append(added["stepId"])
        suite = await call(
            "atf_suite_create", {"name": f"[understudy-actout] {tag}", "testIds": [test_id]}
        )
        run = await call("atf_suite_run", {"suiteId": suite["sysId"]})
        t0 = time.monotonic()
        while time.monotonic() - t0 < 300:
            await anyio.sleep(10)
            st = await call("atf_run_status", {"progressId": run["progressId"]})
            if st.get("done"):
                await call("atf_run_results", {"resultId": st["resultId"]}, keep=1500)
                break
    return log


def main(ids: list[str]) -> int:
    since = CleanPoint(REPO / "runs" / "clean_point.json").read()
    if since is None:
        print("no clean point")
        return 2
    tables = FAMILY_TABLES[FAMILY]
    env = load_env(REPO / ".env")
    bad = 0
    with PdiClient(env) as pdi:
        if scan(pdi, tables, since):
            print("PDI is not clean; stopping")
            return 3
        for task in load_tasks(REPO / "tasks", role="grader", family=FAMILY):
            if ids and task.id not in ids:
                continue
            start = (datetime.now(UTC) - timedelta(minutes=2)).strftime(STAMP)
            ctx = RunContext(tag="actout")
            name = str(task.checks[0].query).removeprefix("name=")  # type: ignore[union-attr]
            try:
                create_fixtures(pdi, task, ctx)
                steps = answer(task.id, ctx.fixtures)
                for line in anyio.run(act, env, name, steps, task.id):
                    print("   ", line)
                results = [evaluate(c, pdi, ctx) for c in task.checks]
            finally:
                removed = clean(pdi, tables, start, dry_run=False)
            left = scan(pdi, tables, since)
            changed = collateral(pdi, COLLATERAL_TABLES[FAMILY], start)
            failed = [r for r in results if not r.passed]
            bad += len(failed) + len(left) + len(changed)
            print(
                f"{task.id}: {len(results) - len(failed)}/{len(results)} checks pass"
                f" | cleaned {len(removed)} | residue {len(left)} | collateral {len(changed)}"
            )
            for r in failed:
                print(f"   FAIL {r.id}: {r.detail}")
    print("OK" if bad == 0 else f"{bad} problem(s)")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
