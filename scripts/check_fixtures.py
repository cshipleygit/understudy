"""M6 PDI check (writes, cleaned up): fixtures -> checks on the untouched record -> cleanup.

For each task of a family: create its fixtures, run every deterministic check against the
untouched fixture (most should fail; none may be "could not evaluate"), delete what was
created, and confirm the residue scan is clean. No model runs; no API spend.

Usage: uv run python scripts/check_fixtures.py F1-incident
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from understudy.grading.checks import evaluate
from understudy.pdi.cleanup import FAMILY_TABLES, STAMP, CleanPoint, clean, scan
from understudy.pdi.client import PdiClient
from understudy.settings import load_env
from understudy.tasks.fixtures import RunContext, create_fixtures
from understudy.tasks.loader import load_tasks

REPO = Path(__file__).resolve().parents[1]


def main(family: str) -> int:
    since = CleanPoint(REPO / "runs" / "clean_point.json").read()
    if since is None:
        print("no clean point: run `understudy clean --family F --init` first")
        return 2
    tables = FAMILY_TABLES[family]
    bad = 0
    with PdiClient(load_env(REPO / ".env")) as pdi:
        if scan(pdi, tables, since):
            print("PDI is not clean; stopping")
            return 3
        for task in load_tasks(REPO / "tasks", role="grader", family=family):
            start = (datetime.now(UTC) - timedelta(minutes=2)).strftime(STAMP)
            ctx = RunContext(tag="fixturecheck")
            try:
                create_fixtures(pdi, task, ctx)
                inc = ctx.fixtures.get("inc", {})
                results = [evaluate(c, pdi, ctx, sleep=lambda _: None) for c in task.checks]
            finally:
                removed = clean(pdi, tables, start, dry_run=False)
            left = scan(pdi, tables, since)
            broken = [r for r in results if r.detail.startswith("could not evaluate")]
            bad += len(broken) + len(left)
            print(
                f"{task.id}: fixture {inc.get('number', '?')} | untouched: "
                f"{sum(r.passed for r in results)}/{len(results)} checks pass "
                f"({', '.join(r.id for r in results if r.passed) or 'none'}) | "
                f"unevaluable: {len(broken)} | cleaned {len(removed)} | residue {len(left)}"
            )
            for r in broken:
                print(f"   {r.id}: {r.detail}")
    print("OK" if bad == 0 else f"{bad} problem(s)")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
