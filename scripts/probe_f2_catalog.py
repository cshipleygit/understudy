"""M10 probe (writes, cleaned up): what a catalog build creates, and whether cleanup can undo it.

1. Residue scan on the candidate F2 tables (must be clean).
2. Through switchboard (F2 tiers): create an update set, make it current, build one probe
   item with five variable types, attach one existing variable set.
3. List every record the integration user created in the window (by table, via
   `sys_metadata` and the candidate tables), and the grader's view of the item.
4. Clean up: preferences first (back to Default), then repeated passes until nothing is
   left; every refused delete is reported with its HTTP status.

No model runs; no API spend. PDI host never printed.
Usage: uv run python scripts/probe_f2_catalog.py
"""

from __future__ import annotations

import json
import sys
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
    "question_choice",
    "io_set_item",
    "item_option_new",
    "sc_cat_item_category",
    "sc_cat_item",
    "item_option_new_set",
    "sys_translated_text",
    "sys_update_version",
    "sys_update_xml",
    "sys_update_set",
)


async def build(env: dict[str, str], tag: str) -> list[tuple[str, str]]:
    fam = FAMILIES["F2-catalog"]
    out: list[tuple[str, str]] = []
    async with open_session(switchboard_server(env, fam.tiers), list(fam.tools)) as s:

        async def call(name: str, args: dict[str, Any]) -> dict[str, Any]:
            res, _ = await s.call(ToolCall(id=name, name=name, arguments=args))
            out.append((name, res.content[:3000]))
            try:
                return json.loads(res.content)
            except json.JSONDecodeError:
                return {"_text": res.content}

        us = await call("update_set_create", {"name": f"[understudy-probe] F2 {tag}"})
        us_id = (us.get("updateSet") or us).get("sysId") or us.get("sys_id") or ""
        if not us_id:
            us_id = next(
                (v for k, v in _walk(us) if k in ("sysId", "sys_id") and isinstance(v, str)), ""
            )
        await call("update_set_set_current", {"id": us_id})
        await call("update_set_current_get", {})
        await call(
            "catalog_item_build",
            {
                "item": {
                    "name": f"[understudy-probe] Probe item {tag}",
                    "catalogs": ["Service Catalog"],
                    "categories": ["Hardware"],
                    "shortDescription": "Probe item, deleted after the probe",
                },
                "variables": [
                    {
                        "name": "probe_text",
                        "question": "Text",
                        "type": "Single Line Text",
                        "mandatory": True,
                    },
                    {
                        "name": "probe_choice",
                        "question": "Choice",
                        "type": "Select Box",
                        "choices": [
                            {"label": "Alpha", "value": "alpha"},
                            {"label": "Beta", "value": "beta"},
                        ],
                    },
                    {
                        "name": "probe_user",
                        "question": "User",
                        "type": "Reference",
                        "reference": {"table": "sys_user", "qualifier": "active=true"},
                    },
                    {"name": "probe_flag", "question": "Flag", "type": "CheckBox"},
                    {"name": "probe_date", "question": "Date", "type": "Date"},
                ],
            },
        )
    return out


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


def main() -> int:
    since = CleanPoint(REPO / "runs" / "clean_point.json").read()
    if since is None:
        print("no clean point: run `understudy clean --family F --init` first")
        return 2
    env = load_env(REPO / ".env")
    with PdiClient(env) as p:
        pre = created(p, since)
        if pre:
            print("not clean before the probe:", {t: len(r) for t, r in pre.items()})
            return 3
        start = (datetime.now(UTC) - timedelta(minutes=2)).strftime(STAMP)
        tag = datetime.now(UTC).strftime("%H%M%S")
        try:
            for name, text in anyio.run(build, env, tag):
                print(f"--- {name}\n{text}\n")
            meta = p.query(
                "sys_metadata", window_query(p.user, start), fields=["sys_class_name"], limit=1000
            )
            print("sys_metadata by class:", dict(Counter(r["sys_class_name"] for r in meta)))
            print("created by table:", {t: len(r) for t, r in created(p, start).items()})
            item = p.query(
                "sc_cat_item",
                f"nameSTARTSWITH[understudy-probe] Probe item {tag}",
                fields=["sys_id", "name", "category", "sc_catalogs", "active"],
                limit=2,
                display=True,
            )
            print("item (display):", item)
            if item:
                iid = item[0]["sys_id"]
                vs = p.query(
                    "item_option_new",
                    f"cat_item={iid}^ORDERBYorder",
                    fields=[
                        "sys_id",
                        "name",
                        "type",
                        "order",
                        "mandatory",
                        "reference",
                        "reference_qual_condition",
                        "use_reference_qualifier",
                    ],
                    limit=50,
                )
                for v in vs:
                    print("  var:", {k: v[k] for k in v if k != "sys_id"})
                    ch = p.query(
                        "question_choice",
                        f"question={v['sys_id']}^ORDERBYorder",
                        fields=["text", "value", "order"],
                        limit=20,
                    )
                    if ch:
                        print("     choices:", [(c["text"], c["value"], c["order"]) for c in ch])
                print(
                    "  sc_cat_item_category:",
                    p.query(
                        "sc_cat_item_category",
                        f"sc_cat_item={iid}",
                        fields=["sc_category"],
                        limit=5,
                        display=True,
                    ),
                )
                xml = p.query(
                    "sys_update_xml",
                    f"nameENDSWITH{iid}",
                    fields=["name", "update_set", "type", "action"],
                    limit=5,
                    display=True,
                )
                print(
                    "  item update xml:",
                    [(x["name"][:40], x["update_set"][:40], x["action"]) for x in xml],
                )
        finally:
            print("\n=== cleanup")
            for rnd in range(1, 5):
                found = created(p, start)
                if not found:
                    print(f"pass {rnd}: nothing left")
                    break
                print(f"pass {rnd}:", {t: len(r) for t, r in found.items()})
                for t in CANDIDATES:
                    for r in found.get(t, []):
                        try:
                            p.delete(t, r["sys_id"])
                        except PdiError as exc:
                            if exc.status != 404:
                                print(f"  delete {t} refused: HTTP {exc.status} {str(exc)[:120]}")
            left = created(p, since)
            print("residue since clean point:", {t: len(r) for t, r in left.items()} or 0)
    return 0


if __name__ == "__main__":
    sys.exit(main())
