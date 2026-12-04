"""M9: every student x {C0, C1} x the F1 test tasks x 3 seeds, one model at a time.

Free (local models, `--no-judge`); writes to the PDI and cleans up after every run.
Stops at the first failing batch (a harness error needs fixing first). Safe to start
again: a test cell that already has a counted run is skipped. Keeps Windows from
idle-sleeping while it runs (no setting is changed; it ends with the process).

  uv run python scripts/run_f1_students.py
"""

from __future__ import annotations

import ctypes
import subprocess
import sys
from pathlib import Path

from understudy.tasks.loader import load_tasks

REPO = Path(__file__).resolve().parents[1]
MODELS = ("gemma4:12b", "qwen3.5:9b", "qwen3.5:4b")
FAMILY = "F1-incident"
SKILL = f"skills/{FAMILY}/v1/SKILL.md"
ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
ENTRY = "from understudy.cli import main; main()"  # the `understudy` command


def keep_awake() -> None:
    if sys.platform == "win32":
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)


def main() -> int:
    keep_awake()
    tasks = load_tasks(REPO / "tasks", role="grader", family=FAMILY)
    test_ids = ",".join(sorted(t.id for t in tasks if t.split == "test"))
    for model in MODELS:
        for condition in ("C0", "C1"):
            argv = [sys.executable, "-u", "-c", ENTRY, "run", "--tasks", test_ids]
            argv += ["--model", model, "--condition", condition, "--repeats", "3", "--no-judge"]
            if condition == "C1":
                argv += ["--skill", SKILL, "--skill-version", "v1"]
            print(f"== {model} {condition}", flush=True)
            res = subprocess.run(argv, cwd=REPO, check=False)  # noqa: S603 - fixed argv, no shell
            if res.returncode != 0:
                print(f"STOPPED: {model} {condition} exited {res.returncode}", flush=True)
                return res.returncode
    print("ALL DONE", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
