"""M14: Opus on the test tasks of the given families x 2 (condition CEIL), one run at a time
under a spend limit.

Paid. Before each run it checks that the ledger plus the most one run can cost stays under
`--max-total` (the owner's limit for the whole ledger). Repeat 1 runs on every task before
repeat 2, so a stop at the limit leaves whole repeats. Unjudged (`--no-judge`; F2-F4 have no
judge). Runs only when nothing else is using the PDI. Safe to start again: `understudy run`
skips a test cell that already has a counted run.

  uv run python scripts/run_ceiling.py --max-total 14.83 F2-catalog F3-business-rule F4-atf
"""

from __future__ import annotations

import argparse
import ctypes
import subprocess
import sys
from pathlib import Path

from understudy.ledger import PER_RUN_CAP_USD, Ledger
from understudy.tasks.loader import load_tasks

REPO = Path(__file__).resolve().parents[1]
MODEL = "claude-opus-5-5"
REPEATS = 2
# A run is stopped after the call that passes its cap, so it can overshoot by that one call:
# 32K output tokens at $20/MTok plus its input is under $0.80.
WORST_RUN_USD = PER_RUN_CAP_USD + 0.80
ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
ENTRY = "from understudy.cli import main; main()"  # the `understudy` command


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--max-total", type=float, required=True, help="Ledger limit in USD.")
    parser.add_argument("families", nargs="+", help="e.g. F2-catalog F3-business-rule")
    args = parser.parse_args()
    limit = float(args.max_total)
    if sys.platform == "win32":
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
    ledger = Ledger(REPO / "results" / "ledger.jsonl")
    test_ids: list[str] = []
    for family in args.families:
        tasks = load_tasks(REPO / "tasks", role="grader", family=family)
        test_ids += sorted(t.id for t in tasks if t.split == "test")
    for repeat in range(1, REPEATS + 1):
        for task_id in test_ids:
            spent = ledger.spent()
            if spent + WORST_RUN_USD > limit:
                print(f"STOPPED: ${spent:.4f} spent; one more run could pass ${limit:.2f}")
                return 5
            argv = [sys.executable, "-u", "-c", ENTRY, "run", "--tasks", task_id]
            argv += ["--model", MODEL, "--condition", "CEIL", "--repeats", str(repeat)]
            argv += ["--allow-paid", "--no-judge"]
            res = subprocess.run(argv, cwd=REPO, check=False)  # noqa: S603 - fixed argv, no shell
            if res.returncode != 0:
                print(f"STOPPED: {task_id} repeat {repeat} exited {res.returncode}")
                return res.returncode
            print(f"ledger ${ledger.spent():.4f} after {task_id} repeat {repeat}", flush=True)
    print("ALL DONE")
    return 0


if __name__ == "__main__":
    sys.exit(main())
