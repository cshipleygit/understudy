"""M12 probe (writes, cleaned up): out-of-box server behaviours an F4 ATF test can assert.

Through the PDI client (the grader path; business rules run as for a server-side insert):
  a. incident priority from impact/urgency, and after an urgency update
  b. problem priority and default state
  c. change_request defaults (state, approval, risk)
  d. resolving an incident: resolved_at / resolved_by
  e. resolving a parent incident: does its child follow?
Every record's short description starts with `[understudy-probe]`; all are deleted at the end.
No model runs; no API spend. PDI host never printed.
Usage: uv run python scripts/probe_f4_behaviour.py
"""

from __future__ import annotations

import contextlib
import sys
import time
from pathlib import Path
from typing import Any

from understudy.pdi.client import PdiClient, PdiError
from understudy.settings import load_env

REPO = Path(__file__).resolve().parents[1]
M = "[understudy-probe]"


def main() -> int:
    env = load_env(REPO / ".env")
    made: list[tuple[str, str]] = []
    with PdiClient(env) as p:

        def new(table: str, vals: dict[str, Any]) -> dict[str, Any]:
            row = p.create(table, vals)
            made.append((table, row["sys_id"]))
            return row

        def show(label: str, row: dict[str, Any], fields: tuple[str, ...]) -> None:
            print(label, {f: row.get(f) for f in fields})

        try:
            closes = p.query(
                "sys_choice",
                "name=incident^element=close_code^inactive=false",
                fields=["value"],
                limit=20,
            )
            print("incident close codes:", [c["value"] for c in closes])
            pf = ("priority", "state", "impact", "urgency")
            for imp, urg in (("2", "2"), ("3", "3"), ("3", "1"), ("1", "3")):
                r = new(
                    "incident",
                    {"short_description": f"{M} a {imp}{urg}", "impact": imp, "urgency": urg},
                )
                show(f"a incident {imp}/{urg}:", r, pf)
            r = new("incident", {"short_description": f"{M} a upd", "impact": "3", "urgency": "3"})
            u = p.update("incident", r["sys_id"], {"urgency": "1"})
            show("a incident 3/3 then urgency 1:", u, pf)

            r = new("problem", {"short_description": f"{M} b", "impact": "1", "urgency": "2"})
            show("b problem 1/2:", r, (*pf, "problem_state"))

            r = new("change_request", {"short_description": f"{M} c", "type": "normal"})
            show(
                "c change normal:",
                r,
                ("state", "approval", "risk", "impact", "priority", "type", "phase"),
            )

            code = closes[0]["value"] if closes else ""
            r = new("incident", {"short_description": f"{M} d", "impact": "3", "urgency": "3"})
            u = p.update(
                "incident", r["sys_id"], {"state": "6", "close_code": code, "close_notes": f"{M} d"}
            )
            show(
                "d resolved:",
                u,
                (
                    "state",
                    "incident_state",
                    "resolved_at",
                    "resolved_by",
                    "closed_at",
                    "close_code",
                ),
            )

            parent = new(
                "incident", {"short_description": f"{M} e parent", "impact": "3", "urgency": "3"}
            )
            child = new(
                "incident",
                {
                    "short_description": f"{M} e child",
                    "impact": "3",
                    "urgency": "3",
                    "parent_incident": parent["sys_id"],
                },
            )
            p.update(
                "incident",
                parent["sys_id"],
                {"state": "6", "close_code": code, "close_notes": f"{M} e"},
            )
            for wait in (0, 3, 10):
                time.sleep(wait)
                c = p.get("incident", child["sys_id"])
                show(
                    f"e child after +{wait}s:",
                    c,
                    ("state", "close_code", "close_notes", "resolved_at"),
                )
        finally:
            for table, sid in reversed(made):
                with contextlib.suppress(PdiError):
                    p.delete(table, sid)
            left = p.count("task", f"short_descriptionSTARTSWITH{M}")
            print("probe tasks left:", left)
    return 0


if __name__ == "__main__":
    sys.exit(main())
