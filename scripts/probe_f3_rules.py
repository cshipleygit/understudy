"""M11 probe (writes, cleaned up): how business rules behave on the PDI, and what cleanup needs.

1. Residue scan on the candidate F3 tables (must be clean).
2. Through switchboard (F3 tiers): create an update set, make it current, create probe
   business rules on `incident` with `dev_artifact_create`. Every rule only fires for
   records whose short description starts with its own `[understudy-probe] Rn` marker.
   R1 before insert, advanced, sets description + work note.
   R2 same, but `advanced` left out (does the script still run?).
   R3 async insert, sets description and calls current.update() (how long does it take?).
   R4 before insert, `abort_action` true, no script (what does a REST insert see?).
   R5 before insert, script current.setAbortAction(true) (same question).
   R6 before update, condition `current.urgency.changes()` (fires only on urgency change?).
   R7 only collection + when + script (which defaults does the platform fill in?).
3. Fire each through the PDI client (grader path), read the effects, then delete the
   incidents and look for journal rows left behind.
4. Clean up: preferences first, then repeated passes; report refused deletes, rows written
   as `system`, tombstones.

No model runs; no API spend. PDI host never printed.
Usage: uv run python scripts/probe_f3_rules.py
"""

from __future__ import annotations

import contextlib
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
    "sys_script",
    "sys_journal_field",
    "task_ci",
    "task_sla",
    "task",
    "sys_update_version",
    "sys_update_xml",
    "sys_metadata_delete",
    "sys_update_set",
)
M = "[understudy-probe]"


def rules() -> list[tuple[str, dict[str, Any]]]:
    def sd(n: str) -> str:
        return f"short_descriptionSTARTSWITH{M} {n}^EQ"

    return [
        (
            "R1",
            {
                "name": f"{M} R1 before insert",
                "collection": "incident",
                "when": "before",
                "order": 100,
                "active": True,
                "advanced": True,
                "action_insert": True,
                "filter_condition": sd("R1"),
                "script": "(function executeRule(current, previous) {\n"
                "  current.description = 'R1 fired';\n"
                "  current.work_notes = 'R1 note';\n"
                "})(current, previous);",
            },
        ),
        (
            "R2",
            {
                "name": f"{M} R2 no advanced flag",
                "collection": "incident",
                "when": "before",
                "action_insert": True,
                "filter_condition": sd("R2"),
                "script": "current.description = 'R2 fired';",
            },
        ),
        (
            "R3",
            {
                "name": f"{M} R3 async",
                "collection": "incident",
                "when": "async",
                "advanced": True,
                "action_insert": True,
                "filter_condition": sd("R3"),
                "script": "current.description = 'R3 fired';\ncurrent.update();",
            },
        ),
        (
            "R4",
            {
                "name": f"{M} R4 abort action",
                "collection": "incident",
                "when": "before",
                "action_insert": True,
                "filter_condition": sd("R4"),
                "abort_action": True,
                "add_message": True,
                "message": "R4 blocked",
            },
        ),
        (
            "R5",
            {
                "name": f"{M} R5 setAbortAction",
                "collection": "incident",
                "when": "before",
                "advanced": True,
                "action_insert": True,
                "filter_condition": sd("R5"),
                "script": "gs.addErrorMessage('R5 blocked');\ncurrent.setAbortAction(true);",
            },
        ),
        (
            "R6",
            {
                "name": f"{M} R6 changes",
                "collection": "incident",
                "when": "before",
                "advanced": True,
                "action_update": True,
                "filter_condition": sd("R6"),
                "condition": "current.urgency.changes()",
                "script": "current.description = 'R6 fired';",
            },
        ),
        (
            "R7",
            {
                "name": f"{M} R7 defaults",
                "collection": "incident",
                "when": "before",
                "script": "current.description = 'R7 fired';",
            },
        ),
    ]


async def build(env: dict[str, str], tag: str) -> tuple[list[tuple[str, str]], dict[str, str]]:
    fam = FAMILIES["F3-business-rule"]
    out: list[tuple[str, str]] = []
    ids: dict[str, str] = {}
    async with open_session(switchboard_server(env, fam.tiers), list(fam.tools)) as s:

        async def call(name: str, args: dict[str, Any]) -> dict[str, Any]:
            res, _ = await s.call(ToolCall(id=name, name=name, arguments=args))
            out.append((name, res.content[:2500]))
            try:
                return json.loads(res.content)
            except json.JSONDecodeError:
                return {"_text": res.content}

        us = await call("update_set_create", {"name": f"{M} F3 {tag}"})
        us_id = us["updateSet"]["sysId"]
        await call("update_set_set_current", {"id": us_id})
        for key, fields in rules():
            await call("dev_artifact_create", {"type": "business_rule", "fields": fields})
            ids[key] = str(fields["name"])
        await call("dev_artifact_get", {"type": "business_rule", "id": ids["R7"]})
    return out, ids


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


def notes(p: PdiClient, sys_id: str) -> list[str]:
    rows = p.query(
        "sys_journal_field", f"element_id={sys_id}", fields=["element", "value"], limit=20
    )
    return [f"{r['element']}: {r['value'][:60]}" for r in rows]


def fire(p: PdiClient, created_ids: list[str]) -> None:
    def insert(n: str, extra: dict[str, Any] | None = None) -> dict[str, Any] | None:
        vals = {"short_description": f"{M} {n} test", "impact": "3", "urgency": "3"}
        vals.update(extra or {})
        t0 = time.monotonic()
        try:
            row = p.create("incident", vals)
        except PdiError as exc:
            print(f"{n} insert: refused HTTP {exc.status}: {str(exc)[:300]}")
            left = p.count("incident", f"short_description={M} {n} test")
            print(f"{n}   incidents with that short description afterwards: {left}")
            return None
        created_ids.append(row["sys_id"])
        print(f"{n} insert: {time.monotonic() - t0:.1f}s, description={row['description']!r}")
        return row

    for n in ("R1", "R2", "R7"):
        row = insert(n)
        if row:
            print(f"{n}   journal: {notes(p, row['sys_id'])}")
    row = insert("R3")
    if row:
        t0 = time.monotonic()
        desc = ""
        while time.monotonic() - t0 < 90:
            desc = p.get("incident", row["sys_id"]).get("description", "")
            if desc:
                break
            time.sleep(1)
        print(f"R3 async: description={desc!r} after {time.monotonic() - t0:.1f}s")
    insert("R4")
    insert("R5")
    row = insert("R6")
    if row:
        a = p.update("incident", row["sys_id"], {"category": "software"})
        print(f"R6 update category only: description={a['description']!r}")
        b = p.update("incident", row["sys_id"], {"urgency": "2"})
        print(f"R6 update urgency: description={b['description']!r}")
    # no-condition rule check: R7 has no action_insert, so it should not have fired above
    for sid in list(created_ids):
        p.delete("incident", sid)
        print(f"after delete {sid[:6]}…: journal rows left {len(notes(p, sid))}")


def main() -> int:
    since = CleanPoint(REPO / "runs" / "clean_point.json").read()
    if since is None:
        print("no clean point")
        return 2
    env = load_env(REPO / ".env")
    with PdiClient(env) as p:
        # sys_update_version rows from earlier milestones can't be deleted (403): not residue
        pre = {t: r for t, r in created(p, since).items() if t != "sys_update_version"}
        if pre:
            print("not clean before the probe:", {t: len(r) for t, r in pre.items()})
            return 3
        start = (datetime.now(UTC) - timedelta(minutes=2)).strftime(STAMP)
        tag = datetime.now(UTC).strftime("%H%M%S")
        incidents: list[str] = []
        try:
            out, ids = anyio.run(build, env, tag)
            for name, text in out:
                print(f"--- {name}\n{text}\n")
            for key, rname in ids.items():
                found_rules = p.query("sys_script", f"name={rname}", limit=2)
                if len(found_rules) != 1:
                    print(f"{key}: {len(found_rules)} rules named so")
                    continue
                r = found_rules[0]
                keep = (
                    "name",
                    "collection",
                    "when",
                    "order",
                    "priority",
                    "active",
                    "advanced",
                    "action_insert",
                    "action_update",
                    "action_delete",
                    "action_query",
                    "abort_action",
                    "add_message",
                    "filter_condition",
                    "condition",
                    "sys_scope",
                    "sys_class_name",
                )
                print(f"{key} stored:", {k: r.get(k) for k in keep})
            meta = p.query(
                "sys_metadata", window_query(p.user, start), fields=["sys_class_name"], limit=1000
            )
            print("sys_metadata by class:", dict(Counter(r["sys_class_name"] for r in meta)))
            fire(p, incidents)
            print("created by table:", {t: len(r) for t, r in created(p, start).items()})
        finally:
            print("\n=== cleanup")
            for sid in incidents:
                with contextlib.suppress(PdiError):
                    p.delete("incident", sid)
            for rnd in range(1, 5):
                found = created(p, start)
                if not found:
                    print(f"pass {rnd}: nothing left")
                    break
                print(f"pass {rnd}:", {t: len(r) for t, r in found.items()})
                for t in CANDIDATES:
                    if t == "sys_update_version":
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
                f"nameSTARTSWITHsys_script_^sys_created_by=system^sys_created_on>={start}",
                fields=["sys_id", "name", "action", "update_set"],
                limit=50,
                display=True,
            )
            print(
                "sys_script rows written as system:",
                [(r["action"], r["update_set"]) for r in sysrows],
            )
            left = created(p, since)
            print(
                "residue since clean point:",
                {t: len(r) for t, r in left.items() if t != "sys_update_version"} or 0,
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
