"""M10 grader check (writes, cleaned up): act out a correct answer for each F2 task.

For each task: fixtures -> a scripted correct build through switchboard (update set
created and made current, then one `catalog_item_build`) -> every check must pass ->
cleanup -> residue scan. A check that fails here is a grader bug, not a model error.
No model runs; no API spend. PDI host never printed.

Usage: uv run python scripts/act_out_f2.py [task ids...]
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
from understudy.pdi.cleanup import FAMILY_TABLES, STAMP, CleanPoint, clean, scan
from understudy.pdi.client import PdiClient
from understudy.settings import load_env
from understudy.tasks.fixtures import RunContext, create_fixtures
from understudy.tasks.loader import load_tasks
from understudy.tools.mcp_client import open_session, switchboard_server
from understudy.tools.subset import FAMILIES

REPO = Path(__file__).resolve().parents[1]
FAMILY = "F2-catalog"


def v(name: str, question: str, type_: str, **extra: Any) -> dict[str, Any]:
    return {"name": name, "question": question, "type": type_, **extra}


def choices(*pairs: tuple[str, str]) -> list[dict[str, str]]:
    return [{"label": label, "value": value} for label, value in pairs]


def definition(task_id: str, ctx: RunContext) -> dict[str, Any]:
    """The correct `catalog_item_build` arguments, written from each task's prompt."""
    fx = ctx.fixtures
    if task_id == "F2-T01":
        return {
            "item": {
                "name": "Training Room AV Repair",
                "catalogs": ["Service Catalog"],
                "categories": ["Office"],
            },
            "variables": [
                v("room_name", "Which training room?", "Single Line Text", mandatory=True),
                v(
                    "issue_type",
                    "What is wrong?",
                    "Select Box",
                    mandatory=True,
                    choices=choices(
                        ("Projector", "projector"),
                        ("Screen", "screen"),
                        ("Sound", "sound"),
                        ("Other", "other"),
                    ),
                ),
                v("needed_by", "When do you need it fixed?", "Date"),
                v("session_running", "Is a session running right now?", "CheckBox"),
            ],
        }
    if task_id == "F2-T02":
        return {
            "item": {
                "name": "Visitor Wi-Fi Access",
                "catalogs": ["Service Catalog"],
                "categories": ["Security and Access"],
            },
            "variables": [
                v("visitor_name", "Visitor's full name", "Single Line Text", mandatory=True),
                v(
                    "host",
                    "Who is hosting the visitor?",
                    "Reference",
                    mandatory=True,
                    reference={"table": "sys_user"},
                ),
                v("visit_date", "Date of the visit", "Date", mandatory=True),
                v(
                    "access_length",
                    "How long is access needed?",
                    "Select Box",
                    choices=choices(
                        ("One day", "one_day"), ("One week", "one_week"), ("One month", "one_month")
                    ),
                ),
                v("purpose", "Purpose of the visit", "Multi Line Text"),
            ],
        }
    if task_id == "F2-T03":
        return {
            "item": {
                "name": "Log Export Request",
                "catalogs": ["Technical Catalog"],
                "categories": ["Infrastructure"],
            },
            "variables": [
                v("host_name", "Server host name", "Single Line Text", mandatory=True),
                v(
                    "log_type",
                    "Which logs do you need?",
                    "Select Box",
                    mandatory=True,
                    choices=choices(("Application", "app"), ("System", "sys"), ("Security", "sec")),
                ),
                v("include_archived", "Include archived logs?", "Yes / No"),
                v("ticket_number", "Related incident or change number", "Single Line Text"),
                v("deliver_by", "Deliver by", "Date"),
            ],
        }
    if task_id == "F2-T04":
        return {
            "item": {
                "name": "Shared Mailbox Request",
                "catalogs": ["Service Catalog"],
                "categories": ["Application and Account Access"],
            },
            "variables": [
                v("mailbox_name", "Name of the shared mailbox", "Single Line Text", mandatory=True),
                v(
                    "mailbox_owner",
                    "Who will own the mailbox?",
                    "Reference",
                    mandatory=True,
                    reference={"table": "sys_user", "qualifier": "active=true"},
                ),
                v(
                    "access_level",
                    "What access do members need?",
                    "Select Box",
                    mandatory=True,
                    choices=choices(
                        ("Read only", "read"), ("Send as", "send_as"), ("Full access", "full")
                    ),
                ),
                v("go_live", "When should it be ready?", "Date"),
            ],
        }
    if task_id == "F2-T05":
        return {
            "item": {
                "name": "Bicycle Locker Request",
                "catalogs": ["Service Catalog"],
                "categories": ["Furniture and Decor"],
            },
            "variables": [
                v(
                    "locker_size",
                    "Which locker size?",
                    "Select Box",
                    mandatory=True,
                    choices=choices(("Standard", "standard"), ("Large for e-bikes", "large")),
                ),
                v("start_date", "From which date?", "Date", mandatory=True),
                v("needs_charging", "Do you need a charging point?", "CheckBox"),
            ],
            "variableSets": ["Workplace Location Details"],
        }
    if task_id == "F2-T06":
        return {
            "item": {
                "id": fx["item"]["sys_id"],
                "name": "Language Course Enrollment",
                "catalogs": ["Service Catalog"],
            },
            "variables": [
                v(
                    "level",
                    "Your current level",
                    "Select Box",
                    mandatory=True,
                    after="course_language",
                    choices=choices(
                        ("Beginner", "beginner"),
                        ("Intermediate", "intermediate"),
                        ("Advanced", "advanced"),
                    ),
                ),
                {"name": "employee_id", "mandatory": True},
            ],
        }
    if task_id == "F2-T07":
        return {
            "item": {
                "id": fx["item"]["sys_id"],
                "name": "Dashboard Subscription Request",
                "catalogs": ["Technical Catalog"],
            },
            "variables": [
                v(
                    "attach_pdf",
                    "Attach the dashboard as a PDF?",
                    "Yes / No",
                    after="recipients_note",
                )
            ],
            "variableSets": ["Subscription Schedule"],
        }
    raise KeyError(task_id)


async def act(env: dict[str, str], task_id: str, ctx: RunContext) -> list[str]:
    fam = FAMILIES[FAMILY]
    log: list[str] = []
    async with open_session(switchboard_server(env, fam.tiers), list(fam.tools)) as s:

        async def call(name: str, args: dict[str, Any]) -> dict[str, Any]:
            res, _ = await s.call(ToolCall(id=name, name=name, arguments=args))
            log.append(f"{name}: {'ERROR ' if res.is_error else ''}{res.content[:400]}")
            return json.loads(res.content) if not res.is_error else {}

        us = await call("update_set_create", {"name": f"[understudy-actout] {task_id}"})
        await call("update_set_set_current", {"id": us["updateSet"]["sysId"]})
        await call("catalog_item_build", definition(task_id, ctx))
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
                create_fixtures(pdi, task, ctx)
                for line in anyio.run(act, env, task.id, ctx):
                    print("   ", line)
                results = [evaluate(c, pdi, ctx, sleep=lambda _: None) for c in task.checks]
            finally:
                removed = clean(pdi, tables, start, dry_run=False)
            left = scan(pdi, tables, since)
            failed = [r for r in results if not r.passed]
            bad += len(failed) + len(left)
            print(
                f"{task.id}: {len(results) - len(failed)}/{len(results)} checks pass"
                f" | cleaned {len(removed)} | residue {len(left)}"
            )
            for r in failed:
                print(f"   FAIL {r.id}: {r.detail}")
    print("OK" if bad == 0 else f"{bad} problem(s)")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
