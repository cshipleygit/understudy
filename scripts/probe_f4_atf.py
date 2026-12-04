"""M12 probe (writes, cleaned up): how ATF tests are built, run and cleaned up on the PDI.

1. Residue scan on the candidate F4 tables (must be clean since the clean point).
2. Through switchboard (F4 tiers): environment check, server-side step configs, the inputs of
   Record Insert / Update / Query / Validation. Then an update set, and two tests:
   P1 Record Insert (incident, impact 1, urgency 1) → Record Validation priority=1 (should pass)
   P2 Record Insert (same) → Record Update (state) → Record Validation priority=5 (should fail)
   The validation steps are added with `atf_step_add` after the test exists, because a
   step-output reference needs the insert step's sys_id. One suite holds both; it is run,
   polled and its results read.
3. PDI client reads: stored steps, value rows, data-pill rows, test results, whether the
   test's incident was rolled back, every candidate table the run wrote to, sys_metadata
   classes written in the window.
4. Clean up: preferences first, then repeated passes; report refused deletes, rows written
   as `system`, tombstones.

No model runs; no API spend. PDI host never printed.
Usage: uv run python scripts/probe_f4_atf.py
"""

from __future__ import annotations

import json
import sys
import time
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import anyio

from understudy.models.base import ToolCall
from understudy.pdi.cleanup import STAMP, CleanPoint, window_query
from understudy.pdi.client import PdiClient, PdiError
from understudy.settings import load_env
from understudy.tools.mcp_client import open_session, switchboard_server
from understudy.tools.subset import FAMILIES

REPO = Path(__file__).resolve().parents[1]
CANDIDATES = (
    "sys_user_preference",
    "sys_atf_test_suite_test",
    "sys_atf_test_suite",
    "sys_element_mapping",
    "sys_variable_value",
    "sys_atf_step",
    "sys_atf_test",
    "sys_atf_test_result_step",
    "sys_atf_test_result_item",
    "sys_atf_test_result",
    "sys_atf_test_suite_result",
    "sys_execution_tracker",
    "sys_progress_worker",
    "sys_rollback_context",
    "sys_rollback_sequence",
    "sys_rollback_incremental",
    "sys_attachment",
    "sys_journal_field",
    "task",
    "sys_update_version",
    "sys_update_xml",
    "sys_metadata_delete",
    "sys_update_set",
)
# sys_update_version can't be deleted (403). The rollback tables also hold the platform's
# Delete Recovery contexts (made when cleanup deletes records): reported, never deleted.
UNDELETABLE = {
    "sys_update_version",
    "sys_rollback_context",
    "sys_rollback_sequence",
    "sys_rollback_incremental",
}
M = "[understudy-probe]"
EXTRA_TOOLS = ["update_set_create", "update_set_set_current", "update_set_current_get"]


def _walk(d: Any) -> list[tuple[str, Any]]:
    items: list[tuple[str, Any]] = []
    if isinstance(d, dict):
        for k, v in d.items():  # pyright: ignore[reportUnknownVariableType]
            items.append((str(k), v))  # pyright: ignore[reportUnknownArgumentType]
            items.extend(_walk(v))
    elif isinstance(d, list):
        for v in d:  # pyright: ignore[reportUnknownVariableType]
            items.extend(_walk(v))
    return items


def _first(d: Any, key: str) -> Any:
    for k, v in _walk(d):
        if k == key and v not in (None, ""):
            return v
    return None


def steps_of(p: PdiClient, test_name: str) -> list[dict[str, Any]]:
    tests = p.query("sys_atf_test", f"name={test_name}", fields=["sys_id"], limit=2)
    if len(tests) != 1:
        return []
    return p.query(
        "sys_atf_step",
        f"test={tests[0]['sys_id']}^ORDERBYorder",
        fields=["sys_id", "order", "step_config", "active"],
        limit=50,
    )


async def build(p: PdiClient, env: dict[str, str], tag: str) -> list[tuple[str, str]]:
    fam = FAMILIES["F4-atf"]
    out: list[tuple[str, str]] = []
    async with open_session(switchboard_server(env, fam.tiers), [*fam.tools, *EXTRA_TOOLS]) as s:

        async def call(name: str, args: dict[str, Any], keep: int = 3000) -> dict[str, Any]:
            res, _ = await s.call(ToolCall(id=name, name=name, arguments=args))
            flag = " (is_error)" if res.is_error else ""
            out.append((f"{name}{flag} {json.dumps(args)[:300]}", res.content[:keep]))
            try:
                return json.loads(res.content)
            except json.JSONDecodeError:
                return {"_text": res.content}

        await call("atf_environment_check", {})
        await call("atf_step_config_list", {"environment": "Server - Independent"}, 6000)
        for cfg in ("Record Insert", "Record Update", "Record Query", "Record Validation"):
            await call("atf_step_config_get", {"id": cfg}, 4000)
        # Before an update set exists: does an ATF write refuse in Default?
        await call("atf_test_create", {"name": f"{M} P0 default {tag}"})
        us = await call("update_set_create", {"name": f"{M} F4 {tag}"})
        await call("update_set_set_current", {"id": us["updateSet"]["sysId"]})

        insert = {
            "stepConfig": "Record Insert",
            "inputs": {
                "table": "incident",
                "field_values": {
                    "short_description": f"{M} {tag} atf insert",
                    "impact": "1",
                    "urgency": "1",
                },
            },
        }
        names = {k: f"{M} {k} {tag}" for k in ("P1", "P2")}
        await call("atf_test_create", {"name": names["P1"], "steps": [insert]})
        await call("atf_test_create", {"name": names["P2"], "steps": [insert]})
        ids: dict[str, str] = {}
        for k, n in names.items():
            st = steps_of(p, n)
            tests = p.query("sys_atf_test", f"name={n}", fields=["sys_id"], limit=1)
            if not st or not tests:
                out.append((f"{k}: test or insert step missing", ""))
                return out
            ids[k] = tests[0]["sys_id"]
            ref = f"{{{{step['{st[0]['sys_id']}'].record_id}}}}"
            if k == "P2":
                await call(
                    "atf_step_add",
                    {
                        "testId": ids[k],
                        "stepConfig": "Record Update",
                        "inputs": {
                            "table": "incident",
                            "record_id": ref,
                            "field_values": {"state": "2"},
                        },
                    },
                )
            await call(
                "atf_step_add",
                {
                    "testId": ids[k],
                    "stepConfig": "Record Validation",
                    "inputs": {
                        "table": "incident",
                        "record_id": ref,
                        "field_values": "priority=1^EQ" if k == "P1" else "priority=5^EQ",
                    },
                },
            )
        await call("atf_test_get", {"id": ids["P2"]}, 6000)
        suite = await call(
            "atf_suite_create", {"name": f"{M} suite {tag}", "testIds": [ids["P1"], ids["P2"]]}
        )
        suite_id = _first(suite, "sysId") or _first(suite, "sys_id")
        run = await call("atf_suite_run", {"suiteId": suite_id})
        progress = _first(run, "progressId")
        t0 = time.monotonic()
        result_id = None
        while progress and time.monotonic() - t0 < 300:
            await anyio.sleep(10)
            st = await call("atf_run_status", {"progressId": progress}, 1500)
            if str(_first(st, "status")) in ("2", "3", "4") or _first(st, "resultId"):
                result_id = _first(st, "resultId")
                out.append((f"run finished after {time.monotonic() - t0:.0f}s", ""))
                break
        if result_id:
            await call(
                "atf_run_results",
                {"resultId": result_id, "includeSteps": True, "failedOnly": False},
                8000,
            )
    return out


def created(p: PdiClient, since: str) -> dict[str, list[dict[str, Any]]]:
    q = window_query(p.user, since)
    found: dict[str, list[dict[str, Any]]] = {}
    for t in CANDIDATES:
        try:
            rows = p.query(t, q, fields=["sys_id", "sys_created_on"], limit=1000)
        except PdiError as exc:
            print(f"  scan {t}: HTTP {exc.status}")
            continue
        if rows:
            found[t] = rows
    return found


def report(p: PdiClient, tag: str, start: str) -> None:
    for k in ("P1", "P2"):
        n = f"{M} {k} {tag}"
        st = steps_of(p, n)
        print(f"\n{k} steps stored:", [(s["order"], s["active"]) for s in st])
        for s in st:
            vals = p.query(
                "sys_variable_value",
                f"document=sys_atf_step^document_key={s['sys_id']}",
                fields=["variable", "value", "sys_created_by"],
                limit=20,
                display=True,
            )
            print(f"  step {s['order']} values:", [(v["variable"], v["value"][:80]) for v in vals])
            print("    created_by:", dict(Counter(v["sys_created_by"] for v in vals)), "(display)")
            maps = p.query(
                "sys_element_mapping", f"id={s['sys_id']}", fields=["field", "value"], limit=10
            )
            print("    data pills:", [(m["field"], m["value"]) for m in maps])
        tests = p.query("sys_atf_test", f"name={n}", fields=["sys_id"], limit=1)
        if tests:
            res = p.query(
                "sys_atf_test_result",
                f"test={tests[0]['sys_id']}^ORDERBYDESCsys_created_on",
                fields=["sys_id", "status", "parent", "sys_created_by", "first_failing_step"],
                limit=5,
            )
            print(f"  test results: {res}")
    left = p.count("incident", f"short_description={M} {tag} atf insert")
    print("\nincidents left from the test inserts (rolled back if 0):", left)
    meta = p.query(
        "sys_metadata", window_query(p.user, start), fields=["sys_class_name"], limit=1000
    )
    print("sys_metadata by class:", dict(Counter(r["sys_class_name"] for r in meta)))
    print("created by table:", {t: len(r) for t, r in created(p, start).items()})


def cleanup(p: PdiClient, start: str) -> None:
    print("\n=== cleanup")
    for rnd in range(1, 6):
        found = created(p, start)
        found = {t: r for t, r in found.items() if t not in UNDELETABLE}
        if not found:
            print(f"pass {rnd}: nothing left")
            break
        print(f"pass {rnd}:", {t: len(r) for t, r in found.items()})
        for t in CANDIDATES:
            if t in UNDELETABLE:
                continue
            for r in found.get(t, []):
                try:
                    if t == "sys_update_set":
                        for x in p.query(
                            "sys_update_xml", f"update_set={r['sys_id']}", fields=["sys_id"]
                        ):
                            p.delete("sys_update_xml", x["sys_id"])
                    p.delete(t, r["sys_id"])
                except PdiError as exc:
                    if exc.status != 404:
                        print(f"  delete {t} refused: HTTP {exc.status} {str(exc)[:120]}")
    sysrows = p.query(
        "sys_update_xml",
        f"nameSTARTSWITHsys_atf_^sys_created_by=system^sys_created_on>={start}",
        fields=["sys_id", "name", "action", "update_set"],
        limit=50,
        display=True,
    )
    print("sys_atf_* rows written as system:", [(r["name"], r["action"]) for r in sysrows])


def main() -> int:
    since = CleanPoint(REPO / "runs" / "clean_point.json").read()
    if since is None:
        print("no clean point")
        return 2
    env = load_env(REPO / ".env")
    with PdiClient(env) as p:
        pre = {t: r for t, r in created(p, since).items() if t not in UNDELETABLE}
        if pre:
            print("not clean before the probe:", {t: len(r) for t, r in pre.items()})
            return 3
        start = (datetime.now(UTC) - timedelta(minutes=2)).strftime(STAMP)
        tag = datetime.now(UTC).strftime("%H%M%S")
        try:
            out = anyio.run(build, p, env, tag)
            for name, text in out:
                print(f"--- {name}\n{text}\n")
            report(p, tag, start)
        finally:
            cleanup(p, start)
            left = created(p, since)
            print(
                "residue since clean point:",
                {t: len(r) for t, r in left.items() if t not in UNDELETABLE} or 0,
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
