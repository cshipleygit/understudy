"""M14 probe (writes, cleaned up): why does the PDI refuse to delete a run's update set?

Replays every tool call of a saved trace through switchboard (no model, no API spend), with
the trace's update set id swapped for the new one. Then deletes everything the replay made
except the update set, tries a raw DELETE on the set (full error body kept), lists every
record that references the set (reference fields to `sys_update_set` from the dictionary),
and retries every 15 s for up to 15 min, printing what changed, until the delete goes
through. Finally cleans up and scans for residue. PDI host never printed.

The trace is read at run time; nothing from it is written to a file here.

  uv run python scripts/probe_cleanup_refusal.py runs/<run_id>.jsonl
"""

from __future__ import annotations

import json
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import anyio

from understudy.models.base import ToolCall
from understudy.pdi.cleanup import FAMILY_TABLES, STAMP, CleanPoint, clean, scan
from understudy.pdi.client import PdiClient
from understudy.settings import load_env
from understudy.tools.mcp_client import open_session, switchboard_server
from understudy.tools.subset import FAMILIES

REPO = Path(__file__).resolve().parents[1]
FAMILY = "F2-catalog"
WAIT_S, PATIENCE_S = 15, 900


def calls_from(trace: Path) -> list[tuple[str, dict[str, Any]]]:
    out: list[tuple[str, dict[str, Any]]] = []
    for line in trace.read_text(encoding="utf-8").splitlines():
        e = json.loads(line)
        if e.get("kind") == "tool_call":
            out.append((e["name"], e.get("arguments") or {}))
    return out


async def replay(
    env: dict[str, str], calls: list[tuple[str, dict[str, Any]]], old_set: str
) -> str | None:
    fam = FAMILIES[FAMILY]
    new_set: str | None = None
    async with open_session(switchboard_server(env, fam.tiers), list(fam.tools)) as s:
        for name, args in calls:
            if name == "update_set_create":
                args = {"name": "[understudy-probe] cleanup refusal"}
            text = json.dumps(args)
            if new_set and old_set:
                text = text.replace(old_set, new_set)
            res, _ = await s.call(ToolCall(id=name, name=name, arguments=json.loads(text)))
            print(f"  {name}: {'ERROR' if res.is_error else 'ok'}", flush=True)
            if name == "update_set_create" and not res.is_error:
                new_set = json.loads(res.content)["updateSet"]["sysId"]
    return new_set


def set_current_ids(calls: list[tuple[str, dict[str, Any]]]) -> list[str]:
    return [a.get("id", "") for n, a in calls if n == "update_set_set_current"]


def references(pdi: PdiClient, sid: str) -> dict[str, int]:
    """Count rows in every table with a reference field to sys_update_set pointing at sid."""
    out: dict[str, int] = {}
    fields = pdi.query(
        "sys_dictionary",
        "internal_type=reference^reference=sys_update_set",
        fields=["name", "element"],
        limit=200,
    )
    for f in fields:
        table, element = f["name"], f["element"]
        try:
            rows = pdi.query(table, f"{element}={sid}", fields=["sys_id"], limit=100)
        except Exception as exc:
            out[f"{table}.{element} (query failed: {str(exc)[:60]})"] = -1
            continue
        if rows:
            out[f"{table}.{element}"] = len(rows)
    return out


def raw_delete(pdi: PdiClient, sid: str) -> tuple[int, str]:
    resp = pdi._http.request("DELETE", f"/api/now/table/sys_update_set/{sid}")
    return resp.status_code, resp.text[:1500]


def main(trace: Path) -> int:
    env = load_env(REPO / ".env")
    since = CleanPoint(REPO / "runs" / "clean_point.json").read()
    tables = FAMILY_TABLES[FAMILY]
    others = tuple(t for t in tables if t != "sys_update_set")
    calls = calls_from(trace)
    old_ids = set_current_ids(calls)
    with PdiClient(env) as pdi:
        if since is None or scan(pdi, tables, since):
            print("PDI is not clean (or no clean point); stopping")
            return 3
        start = (datetime.now(UTC) - timedelta(minutes=2)).strftime(STAMP)
        try:
            new_set = anyio.run(replay, env, calls, old_ids[0] if old_ids else "")
            if new_set is None:
                print("replay made no update set")
                return 4
            print(f"replay done; update set {new_set}", flush=True)
            removed = clean(pdi, others, start, dry_run=False)
            print(f"deleted {len(removed)} record(s), everything but the update set", flush=True)
            prefs = pdi.query(
                "sys_user_preference", f"value={new_set}", fields=["name", "sys_created_on"]
            )
            print(f"preferences pointing at the set: {prefs}", flush=True)
            t0 = time.monotonic()
            last: dict[str, int] | None = None
            while True:
                refs = references(pdi, new_set)
                if refs != last:
                    print(f"[{time.monotonic() - t0:5.0f} s] references: {refs}", flush=True)
                    last = refs
                status, body = raw_delete(pdi, new_set)
                if status == 401:  # one-401 rule: never retry a failed login
                    print("DELETE 401: stopping (ask the owner)")
                    return 5
                if status in (200, 204):
                    print(f"[{time.monotonic() - t0:5.0f} s] DELETE {status}: went through")
                    break
                print(f"[{time.monotonic() - t0:5.0f} s] DELETE {status}: {body}", flush=True)
                if time.monotonic() - t0 > PATIENCE_S:
                    print("still refused; giving up")
                    break
                time.sleep(WAIT_S)
        finally:
            clean(pdi, tables, start, dry_run=False, retry_wait_s=WAIT_S)
        left = scan(pdi, tables, since)
        print(f"residue after the probe: {len(left)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
