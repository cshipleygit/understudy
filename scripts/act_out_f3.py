"""M11 grader check (writes, cleaned up): act out a correct answer for each F3 task.

For each task: a scripted correct build through switchboard (update set created and made
current, then one `dev_artifact_create` of type `business_rule`) -> every check must pass
(the behavioural ones insert and update `[understudy-grade]` records, with real waits for
the async rule) -> cleanup -> residue scan -> collateral scan. A check that fails here is
a grader bug, not a model error. No model runs; no API spend. PDI host never printed.

Holds correct answers for the TEST tasks too: never give this file, or its output, to the
distiller or to a skill author.

Usage: uv run python scripts/act_out_f3.py [task ids...]
"""

from __future__ import annotations

import json
import sys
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
from understudy.tasks.fixtures import RunContext
from understudy.tasks.loader import load_tasks
from understudy.tools.mcp_client import open_session, switchboard_server
from understudy.tools.subset import FAMILIES

REPO = Path(__file__).resolve().parents[1]
FAMILY = "F3-business-rule"


def rule(task_id: str) -> dict[str, Any]:
    if task_id == "F3-T01":
        return {
            "name": "Database incident urgency",
            "collection": "incident",
            "when": "before",
            "order": 150,
            "active": True,
            "action_insert": True,
            "filter_condition": "category=database^EQ",
            "script": "(function executeRule(current, previous) {\n"
            "  current.urgency = 2;\n"
            "  current.work_notes = 'Routed for database review.';\n"
            "})(current, previous);",
        }
    if task_id == "F3-T02":
        return {
            "name": "Default problem description",
            "collection": "problem",
            "when": "before",
            "order": 200,
            "active": True,
            "action_insert": True,
            "filter_condition": "descriptionISEMPTY^EQ",
            "script": "current.description = current.short_description;",
        }
    if task_id == "F3-T03":
        return {
            "name": "High impact service owner note",
            "collection": "incident",
            "when": "before",
            "order": 300,
            "active": True,
            "action_update": True,
            "filter_condition": "impact=1^EQ",
            "script": "current.work_notes = 'High impact: notify the service owner.';",
        }
    if task_id == "F3-T04":
        return {
            "name": "Hardware asset check",
            "collection": "incident",
            "when": "async_always",
            "order": 400,
            "active": True,
            "action_insert": True,
            "filter_condition": "category=hardware^EQ",
            "script": "current.work_notes = 'Asset check queued for the service desk.';\n"
            "current.update();",
        }
    if task_id == "F3-T05":
        return {
            "name": "Urgency change note",
            "collection": "incident",
            "when": "before",
            "order": 250,
            "active": True,
            "action_update": True,
            "condition": "current.urgency.changes()",
            "script": "current.work_notes = 'Urgency changed: re-check the SLA.';",
        }
    if task_id == "F3-T06":
        return {
            "name": "Require description for high impact",
            "collection": "incident",
            "when": "before",
            "order": 50,
            "active": True,
            "action_insert": True,
            "filter_condition": "impact=1^descriptionISEMPTY^EQ",
            "abort_action": True,
        }
    if task_id == "F3-T07":
        return {
            "name": "Lock category on high impact",
            "collection": "incident",
            "when": "before",
            "order": 60,
            "active": True,
            "action_update": True,
            "condition": "current.impact == 1 && current.category.changes()",
            "script": "current.setAbortAction(true);",
        }
    raise KeyError(task_id)


async def act(env: dict[str, str], task_id: str) -> list[str]:
    fam = FAMILIES[FAMILY]
    log: list[str] = []
    async with open_session(switchboard_server(env, fam.tiers), list(fam.tools)) as s:

        async def call(name: str, args: dict[str, Any]) -> dict[str, Any]:
            res, _ = await s.call(ToolCall(id=name, name=name, arguments=args))
            log.append(f"{name}: {'ERROR ' if res.is_error else ''}{res.content[:300]}")
            return json.loads(res.content) if not res.is_error else {}

        us = await call("update_set_create", {"name": f"[understudy-actout] {task_id}"})
        await call("update_set_set_current", {"id": us["updateSet"]["sysId"]})
        await call("dev_artifact_create", {"type": "business_rule", "fields": rule(task_id)})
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
            try:
                for line in anyio.run(act, env, task.id):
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
            for r in results:
                if r.passed and r.id.startswith(("fires", "blocks", "copies")):
                    print(f"   ok {r.id}: {r.detail}")
    print("OK" if bad == 0 else f"{bad} problem(s)")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
