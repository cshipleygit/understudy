"""M16: judge the headline F1 test runs with judge-v4 (after cal4 11/12 and oos3 6/6 passed).

Ablation variants are left exact-only (the owner's spend OK covered the headline runs). Runs
without a work note fail by rule and cost nothing. Stops before the ledger would pass the
limit given (owner: stop and ask at $17.00).

Usage: uv run python scripts/judge_headline.py [--limit 17.0]
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from understudy.cli_ops import _judge_stored  # pyright: ignore[reportPrivateUsage]
from understudy.ledger import Ledger
from understudy.report.aggregate import judge_pending
from understudy.variants import variant_of

REPO = Path(__file__).resolve().parents[1]
RUNS = REPO / "runs"
WORST_CALL = 0.04  # dearest judge-v4 call so far is about $0.02; margin


def main() -> int:
    limit = float(sys.argv[sys.argv.index("--limit") + 1]) if "--limit" in sys.argv else 17.0
    ledger = Ledger(REPO / "results" / "ledger.jsonl")
    todo: list[str] = []
    for path in sorted(RUNS.glob("*.meta.json")):
        meta: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        if (
            meta.get("split") == "test"
            and meta.get("status") != "harness_error"
            and judge_pending(meta)
            and variant_of(meta).label == "headline"
        ):
            todo.append(meta["run_id"])
    print(f"{len(todo)} headline run(s) to judge; ledger ${ledger.spent():.4f}")
    passed = 0
    for i, rid in enumerate(todo, 1):
        if ledger.spent() + WORST_CALL > limit:
            print(f"stopped before {rid}: ledger ${ledger.spent():.4f} + ${WORST_CALL} > ${limit}")
            return 2
        g = _judge_stored(rid)
        passed += bool(g["judge"]["passed"])
        print(f"{i}/{len(todo)} {rid} judge={g['judge']['score']:.2f} success={g['success']}")
    print(f"done: {passed} note(s) passed; ledger ${ledger.spent():.4f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
