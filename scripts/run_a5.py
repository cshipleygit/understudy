"""M15 ablation A5 (SPEC §9.4): workflow tool vs record-level tools, F2 test tasks.

k = 3 per cell for gemma, 2 for Opus (as in the headline).

  gemma4:12b  C0 and C1, `--tools record`  (free, local)
  claude-opus-5-5  CEIL and C1, `--tools record`  (PAID: owner-approved ~$3, through ledger.py)

The record-level subset is the F2 subset without `catalog_item_build`, plus `table_create` and
`table_update`. The C1 skill is the unchanged F2 v1 skill (it names `catalog_item_build`, which
this arm does not offer); report that plainly. Skips cells already counted for this variant.
Stops on `runs/STOP` or `--until HH:MM`. Same conventions as scripts/run_ablations.py.

  uv run python scripts/run_a5.py gemma
  uv run python scripts/run_a5.py opus
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import subprocess
import sys

from run_students import ENTRY, LONGEST_RUN, REPO, STOP_FILE, deadline  # type: ignore[import-not-found]

from understudy.cli_ops import counted_cells
from understudy.variants import Variant

REPEATS = {"gemma": 3, "opus": 2}  # Opus k = 2, as in the headline
TASKS = ["F2-T04", "F2-T05", "F2-T06", "F2-T07"]
SKILL = REPO / "skills" / "F2-catalog" / "v1" / "SKILL.md"
STATUS_FILE = REPO / "runs" / "BATCH_STATUS.txt"
VARIANT = Variant(tool_set="record")


def stop(message: str, code: int) -> int:
    print(message, flush=True)
    STATUS_FILE.write_text(f"{dt.datetime.now():%Y-%m-%d %H:%M} {message}\n", encoding="utf-8")
    return code


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--until", help="Local HH:MM: start no run that could end after it.")
    parser.add_argument("who", choices=["gemma", "opus"])
    args = parser.parse_args()
    end = deadline(args.until)
    doctor = subprocess.run([sys.executable, "-c", ENTRY, "doctor"], cwd=REPO, check=False)  # noqa: S603
    if doctor.returncode != 0:
        return stop("STOPPED: `understudy doctor` has a FAIL (see log); fix it, then start", 1)
    if args.who == "gemma":
        model, conds, paid = "gemma4:12b", ["C0", "C1"], []
    else:
        model, conds, paid = "claude-opus-5-5", ["CEIL", "C1"], ["--allow-paid"]
    sha = hashlib.sha256(SKILL.read_text(encoding="utf-8").encode("utf-8")).hexdigest()
    for cond in conds:
        print(f"== A5 {model} {cond}", flush=True)
        for task_id in TASKS:
            done = counted_cells(REPO / "runs", model, cond, sha if cond == "C1" else None, VARIANT)
            for repeat in range(1, REPEATS[args.who] + 1):
                if repeat in done.get(task_id, set()):
                    continue
                if STOP_FILE.exists():
                    return stop(f"STOPPED: {STOP_FILE.name} found (delete it to resume)", 0)
                if end is not None and dt.datetime.now() + LONGEST_RUN > end:
                    return stop(f"STOPPED: a run started now could pass {args.until}", 0)
                argv = [sys.executable, "-u", "-c", ENTRY, "run", "--tasks", task_id]
                argv += ["--model", model, "--condition", cond, "--repeats", str(repeat)]
                argv += ["--no-judge", "--tools", "record", *paid]
                if cond == "C1":
                    argv += ["--skill", str(SKILL.relative_to(REPO)), "--skill-version", "v1"]
                res = subprocess.run(argv, cwd=REPO, check=False)  # noqa: S603 - no shell
                if res.returncode != 0:
                    return stop(
                        f"STOPPED: A5 {model} {cond} {task_id} r{repeat} exited {res.returncode}",
                        res.returncode,
                    )
    return stop("ALL DONE", 0)


if __name__ == "__main__":
    sys.exit(main())
