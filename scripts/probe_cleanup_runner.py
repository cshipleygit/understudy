"""M14 probe (writes, cleaned up): replay a saved student run through the real runner path.

`runner.run_task` with an adapter that plays back the trace's turns (the same tool calls,
after the same model latency, so the timing matches), then the runner's own grading and
cleanup. No model, no API spend. The probe's trace and record go to a scratch directory
(`--out`), never `runs/`, so they can't count. The update set id in later calls is swapped
for the new one. PDI host never printed.

  uv run python scripts/probe_cleanup_runner.py runs/<run_id>.jsonl --out <scratch dir>
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import anyio

from understudy.ledger import Ledger
from understudy.models.base import Tool, ToolCall, ToolResult, Turn, Usage
from understudy.pdi.cleanup import CleanPoint
from understudy.pdi.client import PdiClient
from understudy.runner import RunSetup, run_task
from understudy.settings import load_env
from understudy.tasks.loader import load_tasks
from understudy.tools.mcp_client import switchboard_server
from understudy.tools.subset import FAMILIES
from understudy.trace import Redactor

REPO = Path(__file__).resolve().parents[1]


class Replay:
    """Plays back a trace's turns; swaps the old update set id for the new one."""

    def __init__(self, trace: Path) -> None:
        self.turns: list[dict[str, Any]] = []
        self.old_set = ""
        self.new_set = ""
        for line in trace.read_text(encoding="utf-8").splitlines():
            e = json.loads(line)
            if e["kind"] == "turn":
                self.turns.append(e)
            elif e["kind"] == "tool_call" and e["name"] == "update_set_set_current":
                self.old_set = self.old_set or e["arguments"].get("id", "")

    @property
    def model(self) -> str:
        return "replay"

    @property
    def settings(self) -> dict[str, Any]:
        return {"provider": "replay"}

    def begin(self, system: str, tools: list[Tool], user: str) -> None:
        pass

    async def next_turn(self) -> Turn:
        e = self.turns.pop(0)
        await asyncio.sleep(float(e.get("latency_s") or 0))
        calls = []
        for c in e.get("tool_calls", []):
            text = json.dumps(c["arguments"])
            if self.old_set and self.new_set:
                text = text.replace(self.old_set, self.new_set)
            calls.append(ToolCall(id=c["id"], name=c["name"], arguments=json.loads(text)))
        print(f"  turn {e.get('n')}: {[c.name for c in calls]}", flush=True)
        return Turn(
            text=e.get("text", ""),
            thinking="",
            tool_calls=calls,
            usage=Usage(input_tokens=0, output_tokens=0),
            stop_reason=e.get("stop_reason", "stop"),
            latency_s=float(e.get("latency_s") or 0),
        )

    def add_tool_results(self, results: list[ToolResult]) -> None:
        for r in results:
            if not r.is_error and '"updateSet"' in r.content and not self.new_set:
                self.new_set = json.loads(r.content)["updateSet"]["sysId"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("trace", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--no-cookies", action="store_true", help="A fresh PDI session per request.")
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    env = load_env(REPO / ".env")
    first = json.loads(args.trace.read_text(encoding="utf-8").splitlines()[0])
    task_id = args.trace.name.split("-")[2] + "-" + args.trace.name.split("-")[3]
    family = next(f for f in FAMILIES if task_id.startswith(f.split("-")[0] + "-"))
    task = next(
        t for t in load_tasks(REPO / "tasks", role="grader", family=family) if t.id == task_id
    )
    since = CleanPoint(REPO / "runs" / "clean_point.json").read()
    if not since or first["kind"] != "start":
        print("no clean point, or not a trace")
        return 2
    setup = RunSetup(
        run_id=f"probe-{task_id}-replay",
        task=task,
        model="replay",
        role="student",
        condition="probe",
        skill=None,
        server=switchboard_server(env, FAMILIES[family].tiers),
        trace_dir=args.out,
        redactor=Redactor([v for k, v in env.items() if k in ("SN_PASSWORD", "ANTHROPIC_API_KEY")]),
        clean_point_utc=since,
    )
    with PdiClient(env) as pdi:
        if args.no_cookies:
            pdi._http.event_hooks["request"] = [lambda req: req.headers.pop("Cookie", None)]
        meta = anyio.run(
            lambda: run_task(
                setup,
                adapter=Replay(args.trace),  # type: ignore[arg-type]
                pdi=pdi,
                ledger=Ledger(args.out / "ledger.jsonl"),
            )
        )
    g = meta.grade or {}
    print(
        f"status={meta.status} detail={meta.status_detail} success={g.get('success')} "
        f"cleaned={meta.totals.get('cleaned')} residue={meta.totals.get('residue_after')}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
