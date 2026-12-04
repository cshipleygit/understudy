"""M15: ablations A1-A4 and A6 (SPEC §9.4), local students only. Free (no judge, no Anthropic).

Phase 1 (A1-A4) uses one test task per family (F1-T04, F2-T04, F3-T04, F4-T04), k = 3:
  A1 gemma4:12b C0, every tool the server registers (`--tools full`)
  A2 each student, C1, `--num-ctx 16384`
  A3 gemma4:12b C1, the skill from a `read_skill` tool (`--skill-delivery tool`)
  A4 gemma4:12b C0 and C1, `--no-think`
Phase 2 (A6): F1 test tasks, each student, C0 and C1, `--max-turns 60`.

Each cell is a separate `understudy run`, which skips a cell already counted *for that variant*
(so a stopped batch resumes, and a headline run never blocks an ablation run). Stops cleanly
between runs on `runs/STOP` or `--until HH:MM`; never kill it mid-run. Runs `understudy doctor`
first. Same conventions as scripts/run_students.py.

  uv run python scripts/run_ablations.py --until 07:30 phase1
  uv run python scripts/run_ablations.py --until 07:30 phase2
  uv run python scripts/run_ablations.py all    # phase 1, then phase 2
"""

from __future__ import annotations

import argparse
import ctypes
import datetime as dt
import hashlib
import subprocess
import sys

from run_students import ENTRY, LONGEST_RUN, REPO, STOP_FILE, deadline  # type: ignore[import-not-found]

from understudy.cli_ops import counted_cells
from understudy.variants import Variant

REPEATS = 3
GEMMA, Q9, Q4 = "gemma4:12b", "qwen3.5:9b", "qwen3.5:4b"
TASKS4 = ["F1-T04", "F2-T04", "F3-T04", "F4-T04"]
F1_TEST = ["F1-T04", "F1-T05", "F1-T06", "F1-T07", "F1-T09"]
FAMILY = {"F1": "F1-incident", "F2": "F2-catalog", "F3": "F3-business-rule", "F4": "F4-atf"}

# (ablation, model, condition, tasks, extra `understudy run` arguments)
Cell = tuple[str, str, str, list[str], list[str]]
PHASE1: list[Cell] = [
    ("A1", GEMMA, "C0", TASKS4, ["--tools", "full"]),
    ("A3", GEMMA, "C1", TASKS4, ["--skill-delivery", "tool"]),
    ("A4", GEMMA, "C0", TASKS4, ["--no-think"]),
    ("A4", GEMMA, "C1", TASKS4, ["--no-think"]),
    ("A2", GEMMA, "C1", TASKS4, ["--num-ctx", "16384"]),
    ("A2", Q9, "C1", TASKS4, ["--num-ctx", "16384"]),
    ("A2", Q4, "C1", TASKS4, ["--num-ctx", "16384"]),
]
PHASE2: list[Cell] = [
    ("A6", m, c, F1_TEST, ["--max-turns", "60"]) for m in (GEMMA, Q4, Q9) for c in ("C0", "C1")
]


STATUS_FILE = REPO / "runs" / "BATCH_STATUS.txt"


def stop(message: str, code: int) -> int:
    """End the batch: print the reason and leave it in a file (the first thing to read)."""
    print(message, flush=True)
    STATUS_FILE.write_text(f"{dt.datetime.now():%Y-%m-%d %H:%M} {message}\n", encoding="utf-8")
    return code


def last_failure() -> str:
    """status_detail of the newest `harness_error` run record ('' if none)."""
    import json

    metas = sorted((REPO / "runs").glob("*.meta.json"), key=lambda p: p.stat().st_mtime)
    if not metas:
        return ""
    meta = json.loads(metas[-1].read_text(encoding="utf-8"))  # only the newest run counts:
    if meta.get("status") == "harness_error":  # a collateral stop (exit 4) must never recover
        return str(meta.get("status_detail") or "")
    return ""


BATCH_START_UTC = dt.datetime.now(dt.UTC).strftime("%Y-%m-%d %H:%M:%S")
RECOVERY_LOG = REPO / "runs" / "BATCH_RECOVERY.log"


def recover() -> bool:
    """Delete leftover records, but only ones created since this batch started (so nothing
    older, such as switchboard's own records, is touched), and write every record to
    runs/BATCH_RECOVERY.log first. Anything older (or an unreadable listing): refuse."""
    listings: list[tuple[str, str]] = []
    for fam in FAMILY.values():
        res = subprocess.run(  # noqa: S603 - no shell
            [sys.executable, "-c", ENTRY, "clean", "--family", fam],
            cwd=REPO,
            capture_output=True,
            text=True,
            check=False,
        )
        listings += [(fam, ln) for ln in res.stdout.splitlines() if ln.startswith("would delete")]
    with RECOVERY_LOG.open("a", encoding="utf-8") as f:
        f.write(f"--- {dt.datetime.now():%Y-%m-%d %H:%M} batch start {BATCH_START_UTC} UTC\n")
        for fam, ln in listings:
            f.write(f"{fam}: {ln}\n")
    for _, ln in listings:
        stamp = ln[ln.rfind("(") + 1 : ln.rfind(")")]
        if len(stamp) != 19 or stamp < BATCH_START_UTC:
            return False
    for fam in FAMILY.values():
        subprocess.run(  # noqa: S603 - no shell
            [sys.executable, "-c", ENTRY, "clean", "--family", fam, "--yes"], cwd=REPO, check=False
        )
    return True


def variant_of_args(extra: list[str]) -> Variant:
    """The Variant that `understudy run` will record for these extra arguments."""
    arg = {a: extra[i + 1] for i, a in enumerate(extra[:-1]) if a.startswith("--")}
    return Variant(
        max_turns=int(arg.get("--max-turns", 30)),
        num_ctx=int(arg.get("--num-ctx", 32768)),
        think=False if "--no-think" in extra else None,
        tool_set=arg.get("--tools", "family"),
        skill_delivery=arg.get("--skill-delivery", "prompt"),
    )


def skill_sha(task_id: str, cond: str) -> str | None:
    if cond != "C1":
        return None
    path = REPO / "skills" / FAMILY[task_id[:2]] / "v1" / "SKILL.md"
    return hashlib.sha256(path.read_text(encoding="utf-8").encode("utf-8")).hexdigest()


def restart_ollama() -> bool:
    """Stop every Ollama process, start the server again and wait up to 2 minutes for it."""
    import time
    import urllib.request

    subprocess.run(
        ["powershell", "-NoProfile", "-Command", "Get-Process ollama* | Stop-Process -Force"],  # noqa: S607
        check=False,
    )
    time.sleep(3)
    subprocess.Popen(
        [r"D:\Ollama\ollama.exe", "serve"],
        creationflags=0x08000000,  # CREATE_NO_WINDOW
    )
    for _ in range(40):
        time.sleep(3)
        try:
            urllib.request.urlopen("http://localhost:11434/api/tags", timeout=3)
            return True
        except OSError:
            continue
    return False


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--until", help="Local HH:MM: start no run that could end after it.")
    parser.add_argument("phase", choices=["phase1", "phase2", "all"])
    args = parser.parse_args()
    # A6 runs can take up to the 15-minute wall limit plus grading, as before.
    end = deadline(args.until)
    doctor = subprocess.run([sys.executable, "-c", ENTRY, "doctor"], cwd=REPO, check=False)  # noqa: S603
    if doctor.returncode != 0:
        return stop("STOPPED: `understudy doctor` has a FAIL (see log); fix it, then start", 1)
    if sys.platform == "win32":
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)
    cells = {"phase1": PHASE1, "phase2": PHASE2, "all": PHASE1 + PHASE2}[args.phase]
    for abl, model, cond, tasks, extra in cells:
        print(f"== {abl} {model} {cond} {' '.join(extra)}", flush=True)
        variant = variant_of_args(extra)
        for task_id in tasks:
            # Same check `understudy run` makes, done here without loading the model.
            done = counted_cells(REPO / "runs", model, cond, skill_sha(task_id, cond), variant)
            for repeat in range(1, REPEATS + 1):
                if repeat in done.get(task_id, set()):
                    continue
                if STOP_FILE.exists():
                    return stop(f"STOPPED: {STOP_FILE.name} found (delete it to resume)", 0)
                if end is not None and dt.datetime.now() + LONGEST_RUN > end:
                    return stop(f"STOPPED: a run started now could pass {args.until}", 0)
                argv = [sys.executable, "-u", "-c", ENTRY, "run", "--tasks", task_id]
                argv += ["--model", model, "--condition", cond, "--repeats", str(repeat)]
                argv += ["--no-judge", *extra]
                if cond == "C1":
                    fam = FAMILY[task_id[:2]]
                    argv += ["--skill", f"skills/{fam}/v1/SKILL.md", "--skill-version", "v1"]
                res = subprocess.run(argv, cwd=REPO, check=False)  # noqa: S603 - no shell
                tries = 0
                while res.returncode == 4 and "out of memory" in last_failure() and tries < 2:
                    # A transient CUDA out-of-memory in Ollama (seen twice, nothing else on the
                    # GPU): restart Ollama, then retry the cell. The failed run stays listed.
                    tries += 1
                    print(f"RECOVERY {tries}: CUDA out of memory; restarting Ollama", flush=True)
                    if not restart_ollama():
                        return stop("STOPPED: Ollama did not come back after a restart", 4)
                    res = subprocess.run(argv, cwd=REPO, check=False)  # noqa: S603 - no shell
                tries = 0
                while res.returncode == 4 and last_failure().startswith("dirty PDI") and tries < 2:
                    # Leftover records from an earlier run (A1 can write to any family's tables):
                    # list and delete them with the project's own cleanup, then retry the cell.
                    tries += 1
                    print(f"RECOVERY {tries}: dirty PDI; cleaning all, retrying", flush=True)
                    if not recover():
                        return stop("STOPPED: recovery refused (runs/BATCH_RECOVERY.log)", 4)
                    res = subprocess.run(argv, cwd=REPO, check=False)  # noqa: S603 - no shell
                if res.returncode != 0:
                    return stop(
                        f"STOPPED: {abl} {model} {cond} {task_id} r{repeat} exited "
                        f"{res.returncode}: {last_failure()}",
                        res.returncode,
                    )
    return stop("ALL DONE", 0)


if __name__ == "__main__":
    sys.exit(main())
