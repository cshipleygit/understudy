"""M14: every student x {C0, C1} x the test tasks of the given families x 3 seeds, one model
at a time.

Free (local models, `--no-judge`); writes to the PDI and cleans up after every run. Stops at
the first failing run (a harness error needs fixing first). Safe to start again: `understudy
run` skips a test cell that already has a counted run, so a stopped batch resumes where it
left off. Keeps Windows from idle-sleeping while it runs (no setting is changed; it ends with
the process).

Stopping cleanly (no interrupted run to clean up): before each run the script checks for the
file `runs/STOP` and for the `--until` time (local, HH:MM); either one ends the batch between
runs. Never kill it mid-run: that leaves a harness interruption and PDI records behind.

  uv run python scripts/run_students.py --until 15:45 F2-catalog F3-business-rule F4-atf

It runs `understudy doctor` first and starts nothing if anything FAILs.
"""

from __future__ import annotations

import argparse
import ctypes
import datetime as dt
import subprocess
import sys
from pathlib import Path

from understudy.tasks.loader import load_tasks

REPO = Path(__file__).resolve().parents[1]
MODELS = ("gemma4:12b", "qwen3.5:9b", "qwen3.5:4b")
REPEATS = 3
STOP_FILE = REPO / "runs" / "STOP"
# The longest run allowed (SPEC: 15 minutes) plus grading and cleanup: a run started later
# than this before `--until` could still be going at that time.
LONGEST_RUN = dt.timedelta(minutes=17)
ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
ENTRY = "from understudy.cli import main; main()"  # the `understudy` command


def deadline(until: str | None) -> dt.datetime | None:
    if until is None:
        return None
    hh, mm = (int(x) for x in until.split(":"))
    now = dt.datetime.now()
    end = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    return end if end > now else end + dt.timedelta(days=1)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--until", help="Local HH:MM: start no run that could end after it.")
    parser.add_argument("families", nargs="+", help="e.g. F2-catalog F3-business-rule")
    args = parser.parse_args()
    end = deadline(args.until)
    # Pre-flight: a sleeping PDI, a stopped Ollama or a GPU still held by another app
    # (doctor FAILs above 1536 MiB in use) would spoil every run, so start none.
    doctor = subprocess.run([sys.executable, "-c", ENTRY, "doctor"], cwd=REPO, check=False)  # noqa: S603
    if doctor.returncode != 0:
        print("STOPPED: `understudy doctor` has a FAIL (see above); fix it, then start again")
        return doctor.returncode
    if sys.platform == "win32":
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
    cells: list[tuple[str, str]] = []  # (family, task id)
    for family in args.families:
        tasks = load_tasks(REPO / "tasks", role="grader", family=family)
        cells += [(family, t.id) for t in sorted(tasks, key=lambda t: t.id) if t.split == "test"]
    for model in MODELS:
        for condition in ("C0", "C1"):
            print(f"== {model} {condition}", flush=True)
            for family, task_id in cells:
                for repeat in range(1, REPEATS + 1):
                    if STOP_FILE.exists():
                        print(f"STOPPED: {STOP_FILE.name} found (delete it to resume)", flush=True)
                        return 0
                    if end is not None and dt.datetime.now() + LONGEST_RUN > end:
                        print(f"STOPPED: a run started now could pass {args.until}", flush=True)
                        return 0
                    argv = [sys.executable, "-u", "-c", ENTRY, "run", "--tasks", task_id]
                    argv += ["--model", model, "--condition", condition]
                    argv += ["--repeats", str(repeat), "--no-judge"]
                    if condition == "C1":
                        argv += ["--skill", f"skills/{family}/v1/SKILL.md", "--skill-version", "v1"]
                    res = subprocess.run(argv, cwd=REPO, check=False)  # noqa: S603 - no shell
                    if res.returncode != 0:
                        print(
                            f"STOPPED: {model} {condition} {task_id} r{repeat} exited "
                            f"{res.returncode}",
                            flush=True,
                        )
                        return res.returncode
    print("ALL DONE", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
