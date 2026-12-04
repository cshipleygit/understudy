"""Judge calibration (SPEC §5.3): the owner hand-labels 12 outputs; the judge must agree on 10+.

  export  Write the latest graded-or-not student runs on a family's TRAIN tasks (with saved
          judge evidence) to results/calibration/<family>-labels.yaml for the owner to label.
  score   Judge every labelled case from its saved evidence (paid: Sonnet 5.5, ~$0.03 each,
          through the ledger; cached) and report agreement with the owner's labels.
  oos-export / oos-score
          The out-of-sample check (M9): 6 fresh student notes from TEST runs, picked before
          any of them is judged, with no model, condition or run id in the labels file (those
          are in a separate key file). The judge must agree on at least 5.
  oos2-export / oos2-score
          The second out-of-sample check (check 1 failed, 2/6; PLAN.md Decisions log): 6
          other runs, same judge, rubric and bar. The file says that only the work note is
          graded and shows each record's content fields. Runs whose note cites a record
          missing from the judge's evidence are left out of the sample.
  (The four modes above are the M6/M9 record: judge-v3 on the saved display records. Don't
  re-run them; the judge is now judge-v4 and their cached verdicts no longer apply.)
  cal4-export / cal4-score
          Re-calibration of judge-v4 (M16): 12 student notes from TRAIN runs not labelled in
          M6, with the evidence built by `grading/evidence.py`, shown exactly as the judge
          gets it. The judge must agree on at least 10.
  oos3-export / oos3-score
          The third out-of-sample check (M16), after cal4 passes: 6 headline student TEST
          runs not used in checks 1 and 2, same file layout. The judge must agree on 5.

Usage:
  uv run python scripts/calibrate_judge.py export F1-incident
  uv run python scripts/calibrate_judge.py score F1-incident
"""

from __future__ import annotations

import json
import random
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import anthropic
import yaml

from understudy.grading.evidence import has_note, judge_evidence, read_events
from understudy.grading.judge import Judge
from understudy.ledger import Ledger
from understudy.settings import load_env
from understudy.tasks.loader import load_tasks
from understudy.variants import variant_of

REPO = Path(__file__).resolve().parents[1]
RUNS = REPO / "runs"
OUT = REPO / "results" / "calibration"
N_CASES = 12
NEEDED = 10
OOS_CASES = 6
OOS_NEEDED = 5
OOS_SEED = 9
OOS2_SEED = 10
CAL4_SEED = 12
OOS3_SEED = 11
RECORD_NUMBER = re.compile(r"\b(?:INC|CHG|PRB|KB)\d{7}\b")
# Left out of the check-2 file: bookkeeping, user names, and the journal fields (the work
# note is shown on its own). `sys_*` fields are left out too.
HIDDEN_FIELDS = frozenset(
    [
        "activity_due",
        "approval",
        "assigned_to",
        "author",
        "business_duration",
        "business_stc",
        "calendar_duration",
        "calendar_stc",
        "comments_and_work_notes",
        "company",
        "escalation",
        "flagged",
        "made_sla",
        "notify",
        "opened_by",
        "reassignment_count",
        "reopen_count",
        "requested_by",
        "resolved_by",
        "sla_due",
        "task_effective_number",
        "upon_approval",
        "upon_reject",
        "work_notes",
    ]
)


def _env() -> dict[str, str]:
    path = REPO / ".env"
    return load_env(path) if path.exists() else {}


def _prompt(run_id: str) -> str:
    for line in (RUNS / f"{run_id}.jsonl").read_text(encoding="utf-8").splitlines():
        e = json.loads(line)
        if e["kind"] == "start":
            return str(e["prompt"])
    return ""


def _evidence(records: dict[str, Any], inc_id: str | None) -> dict[str, list[str]]:
    """Every record the judge sees (except the work notes, shown separately), one line each,
    so the labeller judges completeness from the same evidence as the judge."""
    out: dict[str, list[str]] = {}

    def line(r: dict[str, Any]) -> str:
        bits = [str(r.get("number") or r.get("name") or r.get("sys_id", ""))]
        if r.get("short_description"):
            bits.append(str(r["short_description"]).strip())
        extra = [f"{k}: {r[k]}" for k in ("state", "cmdb_ci", "workflow_state") if r.get(k)]
        return " | ".join(bits + extra)

    for table, rows in records.items():
        if table == "sys_journal_field":
            continue
        if table == "incident":
            rows = [r for r in rows if r.get("sys_id") != inc_id]
            label = "other incidents"
        elif table == "m2m_kb_task":
            out["knowledge attached to this incident"] = [
                str(r.get("kb_knowledge", "")) for r in rows
            ] or ["(none)"]
            continue
        elif table == "cmdb_rel_ci":
            out["CI relationships"] = [
                f"{r.get('parent', '')} -> {r.get('child', '')} ({r.get('type', '')})" for r in rows
            ]
            continue
        else:
            label = {
                "change_request": "changes",
                "problem": "problems",
                "kb_knowledge": "knowledge articles",
            }.get(table, table)
        if rows:
            out[label] = [line(r) for r in rows]
    return out


def _case(m: dict[str, Any], number: int) -> dict[str, Any] | None:
    """What the labeller sees for one run; None if the run wrote no work note."""
    ctx = m["context"]
    notes = [r.get("value", "") for r in ctx["judge_records"].get("sys_journal_field", [])]
    if not any(n.strip() for n in notes):
        return None
    inc_id = ctx.get("fixtures", {}).get("inc", {}).get("sys_id")
    incidents = ctx["judge_records"].get("incident", [])
    inc = next((r for r in incidents if r.get("sys_id") == inc_id), {})
    others = [
        f"{r.get('number', '')}: {r.get('short_description', '')} (state {r.get('state', '')})"
        for r in incidents
        if r.get("sys_id") != inc_id
    ]
    return {
        "case": number,
        "run_id": m["run_id"],
        "task": m["task_id"],
        "incident_now": {
            k: inc.get(k, "")
            for k in ("number", "short_description", "cmdb_ci", "parent_incident", "parent")
        },
        "other_incidents_on_record": others,  # context only: NOT the incident being worked
        "evidence_the_judge_sees": _evidence(ctx["judge_records"], inc_id),
        "work_notes": notes,
        "final_message": ctx.get("final_text", ""),
        "label": "",  # owner: pass or fail
        "why": "",  # owner: optional, one line
    }


def _write_labels(dest: Path, cases: list[dict[str, Any]]) -> None:
    rubric = (REPO / "rubrics" / "F1-findings.md").read_text(encoding="utf-8")
    header = "".join(f"# {line}\n" if line else "#\n" for line in rubric.splitlines())
    header += (
        "#\n# For each case set `label:` to pass or fail: would this note, as written, be good\n"
        "# enough to hand to the person who works the incident? Judge the note, not the model.\n"
        "# `evidence_the_judge_sees` lists every record the judge is given: a note that leaves\n"
        "# out a related one there is incomplete.\n\n"
    )
    body = yaml.safe_dump(cases, sort_keys=False, allow_unicode=True, width=100)
    host = _env().get("SN_ALLOWED_HOST")
    if host:
        body = body.replace(host, "<pdi>")  # the labels file is committed
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(header + body, encoding="utf-8")
    print(f"wrote {len(cases)} case(s) to {dest}")


def export(family: str) -> int:
    train = {t.id: t for t in load_tasks(REPO / "tasks", role="distiller", family=family)}
    metas = sorted(RUNS.glob("*.meta.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    cases: list[dict[str, Any]] = []
    for path in metas:
        m = json.loads(path.read_text(encoding="utf-8"))
        if (
            m.get("task_id") not in train
            or "judge_records" not in m.get("context", {})
            or m.get("role") != "student"
        ):
            continue
        case = _case(m, len(cases) + 1)
        if case is None:
            continue  # a missing note fails by rule; it tells us nothing about the judge
        cases.append(case)
        if len(cases) == N_CASES:
            break
    _write_labels(OUT / f"{family}-labels.yaml", cases)
    return 0


def pick(metas: list[dict[str, Any]], n: int, seed: int) -> list[dict[str, Any]]:
    """A seeded random sample that spreads over model x condition first, then tasks."""
    rng = random.Random(seed)  # noqa: S311 - reproducible sampling, not security
    pool = sorted(metas, key=lambda m: str(m["run_id"]))
    rng.shuffle(pool)
    chosen: list[dict[str, Any]] = []
    groups: Counter[tuple[str, str]] = Counter()
    tasks: Counter[str] = Counter()
    while pool and len(chosen) < n:
        best = min(pool, key=lambda m: (groups[m["model"], m["condition"]], tasks[m["task_id"]]))
        pool.remove(best)
        chosen.append(best)
        groups[best["model"], best["condition"]] += 1
        tasks[best["task_id"]] += 1
    rng.shuffle(chosen)
    return chosen


def _oos_pool(family: str) -> list[dict[str, Any]] | None:
    """Student test runs with a work note; None if any is already judged (not blind)."""
    every = load_tasks(REPO / "tasks", role="grader", family=family)
    test = {t.id for t in every if t.split == "test"}
    pool: list[dict[str, Any]] = []
    for path in RUNS.glob("*.meta.json"):
        m = json.loads(path.read_text(encoding="utf-8"))
        if (
            m.get("task_id") not in test
            or m.get("role") != "student"
            or m.get("status") in (None, "harness_error")
            or "judge_records" not in m.get("context", {})
            or _case(m, 0) is None
        ):
            continue
        if (m.get("grade") or {}).get("judge") is not None:
            print(f"{m['run_id']} is already judged: this sample would not be blind")
            return None
        pool.append(m)
    return pool


def oos_export(family: str) -> int:
    labels = OUT / f"{family}-oos-labels.yaml"
    if labels.exists():
        print(f"{labels} exists; it is never overwritten")
        return 2
    pool = _oos_pool(family)
    if pool is None:
        return 2
    cases: list[dict[str, Any]] = []
    key: dict[str, str] = {}
    for number, m in enumerate(pick(pool, OOS_CASES, OOS_SEED), 1):
        case = _case(m, number)
        if case is None:  # unreachable: runs without a note were filtered out above
            continue
        key[str(number)] = case.pop("run_id")
        cases.append(case)
    _write_labels(labels, cases)
    (OUT / f"{family}-oos-key.json").write_text(
        json.dumps({"seed": OOS_SEED, "pool": len(pool), "cases": key}, indent=2), encoding="utf-8"
    )
    print(f"sampled from {len(pool)} test run(s) with a work note")
    return 0


def cites_unseen(records: dict[str, Any]) -> bool:
    """Whether the work note names a record number the judge's evidence doesn't contain."""
    notes = " ".join(str(r.get("value", "")) for r in records.get("sys_journal_field", []))
    known = {str(r.get("number", "")) for rows in records.values() for r in rows}
    return bool(set(RECORD_NUMBER.findall(notes)) - known)


def _content(records: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    return {
        table: [
            {
                k: v
                for k, v in r.items()
                if str(v).strip() and not k.startswith("sys_") and k not in HIDDEN_FIELDS
            }
            for r in rows
        ]
        for table, rows in records.items()
        if table != "sys_journal_field"
    }


def _case2(m: dict[str, Any], number: int) -> dict[str, Any]:
    ctx = m["context"]
    records = ctx["judge_records"]
    inc_id = ctx.get("fixtures", {}).get("inc", {}).get("sys_id")
    incident = next((r for r in records.get("incident", []) if r.get("sys_id") == inc_id), {})
    return {
        "case": number,
        "task": m["task_id"],
        "incident_being_investigated": incident.get("number", ""),
        "THE_WORK_NOTE_TO_GRADE": [r.get("value", "") for r in records["sys_journal_field"]],
        "label": "",  # owner: pass or fail
        "why": "",  # owner: optional, one line
        "task_given_to_the_model": _prompt(m["run_id"]),
        "records_the_judge_sees": _content(records),
        "final_message_BACKGROUND_ONLY_not_graded": ctx.get("final_text", ""),
    }


def oos2_export(family: str) -> int:
    labels = OUT / f"{family}-oos2-labels.yaml"
    if labels.exists():
        print(f"{labels} exists; it is never overwritten")
        return 2
    pool = _oos_pool(family)
    if pool is None:
        return 2
    first = json.loads((OUT / f"{family}-oos-key.json").read_text(encoding="utf-8"))["cases"]
    unused = [m for m in pool if m["run_id"] not in set(first.values())]
    eligible = [m for m in unused if not cites_unseen(m["context"]["judge_records"])]
    cases: list[dict[str, Any]] = []
    key: dict[str, str] = {}
    for number, m in enumerate(pick(eligible, OOS_CASES, OOS2_SEED), 1):
        key[str(number)] = m["run_id"]
        cases.append(_case2(m, number))
    rubric = (REPO / "rubrics" / "F1-findings.md").read_text(encoding="utf-8")
    header = "".join(f"# {line}\n" if line else "#\n" for line in rubric.splitlines())
    header += (
        "#\n# HOW TO LABEL: set each `label:` to pass or fail by applying the rubric above.\n"
        "# Grade ONLY the text under THE_WORK_NOTE_TO_GRADE. The final message is background:\n"
        "# something that appears only there is not in the note. What the run did to records\n"
        "# (links, fields set) earns nothing here; separate exact checks grade that.\n"
        "# `records_the_judge_sees` is the judge's evidence, without system and bookkeeping\n"
        "# fields.\n\n"
    )
    body = yaml.safe_dump(cases, sort_keys=False, allow_unicode=True, width=100)
    env = _env()
    if env.get("SN_ALLOWED_HOST"):
        body = body.replace(env["SN_ALLOWED_HOST"], "<pdi>")  # the labels file is committed
    labels.write_text(header + body, encoding="utf-8")
    (OUT / f"{family}-oos2-key.json").write_text(
        json.dumps(
            {"seed": OOS2_SEED, "pool": len(eligible), "excluded": len(unused) - len(eligible)}
            | {"cases": key},
            indent=2,
        ),
        encoding="utf-8",
    )
    print(
        f"wrote {len(cases)} case(s) to {labels}; sampled from {len(eligible)} run(s), "
        f"{len(unused) - len(eligible)} left out (note cites a record the judge lacks)"
    )
    return 0


# ------------------------------------------------------------------ judge-v4 (M16)


def _evidence4(m: dict[str, Any]) -> dict[str, Any]:
    return judge_evidence(m["context"], read_events(RUNS / f"{m['run_id']}.jsonl"))


def _case4(m: dict[str, Any], number: int) -> dict[str, Any]:
    """One case as the labeller sees it: the judge's evidence, verbatim."""
    return {
        "case": number,
        "task": m["task_id"],
        "label": "",  # owner: pass or fail
        "why": "",  # owner: optional, one line
        "task_given_to_the_model": _prompt(m["run_id"]),
        "evidence_exactly_as_the_judge_sees_it": _evidence4(m),
        "final_message_BACKGROUND_ONLY_not_graded": m["context"].get("final_text", ""),
    }


def _write4(dest: Path, cases: list[dict[str, Any]]) -> None:
    rubric = (REPO / "rubrics" / "F1-findings.md").read_text(encoding="utf-8")
    header = "".join(f"# {line}\n" if line else "#\n" for line in rubric.splitlines())
    header += (
        "#\n# HOW TO LABEL: set each `label:` to pass or fail by applying the rubric above to\n"
        "# the `work_notes` inside `evidence_exactly_as_the_judge_sees_it`. That block is the\n"
        "# judge's whole evidence; the task text and the final message are what it also gets.\n\n"
    )
    body = yaml.safe_dump(cases, sort_keys=False, allow_unicode=True, width=100)
    host = _env().get("SN_ALLOWED_HOST")
    if host:
        body = body.replace(host, "<pdi>")  # the labels file is committed
    dest.write_text(header + body, encoding="utf-8")


def _student_runs(task_ids: set[str]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for path in RUNS.glob("*.meta.json"):
        m = json.loads(path.read_text(encoding="utf-8"))
        if (
            m.get("task_id") in task_ids
            and m.get("role") == "student"
            and m.get("status") not in (None, "harness_error")
            and "judge_records" in m.get("context", {})
            and variant_of(m).label == "headline"
            and has_note(_evidence4(m))
        ):
            out.append(m)
    return out


def _export4(family: str, stem: str, pool: list[dict[str, Any]], n: int, seed: int) -> int:
    labels = OUT / f"{family}-{stem}-labels.yaml"
    if labels.exists():
        print(f"{labels} exists; it is never overwritten")
        return 2
    if len(pool) < n:
        print(f"only {len(pool)} eligible run(s); {n} needed. Nothing written")
        return 2
    cases: list[dict[str, Any]] = []
    key: dict[str, str] = {}
    for number, m in enumerate(pick(pool, n, seed), 1):
        key[str(number)] = m["run_id"]
        cases.append(_case4(m, number))
    _write4(labels, cases)
    (OUT / f"{family}-{stem}-key.json").write_text(
        json.dumps({"seed": seed, "pool": len(pool), "cases": key}, indent=2), encoding="utf-8"
    )
    print(f"wrote {len(cases)} case(s) to {labels}; sampled from {len(pool)} run(s)")
    return 0


def cal4_export(family: str) -> int:
    train = {t.id for t in load_tasks(REPO / "tasks", role="distiller", family=family)}
    old = yaml.safe_load((OUT / f"{family}-labels.yaml").read_text(encoding="utf-8"))
    used = {str(c["run_id"]) for c in old}
    pool = [m for m in _student_runs(train) if m["run_id"] not in used]
    return _export4(family, "cal4", pool, N_CASES, CAL4_SEED)


def oos3_export(family: str) -> int:
    every = load_tasks(REPO / "tasks", role="grader", family=family)
    test = {t.id for t in every if t.split == "test"}
    agreement = OUT / f"{family}-cal4-agreement.json"
    if (
        not agreement.exists()
        or json.loads(agreement.read_text(encoding="utf-8"))["agree"] < NEEDED
    ):
        print("judge-v4 calibration (cal4) hasn't passed: no out-of-sample export")
        return 2
    used: set[str] = set()
    for stem in ("oos", "oos2"):
        used |= set(
            json.loads((OUT / f"{family}-{stem}-key.json").read_text("utf-8"))["cases"].values()
        )
    pool = [m for m in _student_runs(test) if m["run_id"] not in used]
    if any((m.get("grade") or {}).get("judge") is not None for m in pool):
        print("a run in the pool is already judged: this sample would not be blind")
        return 2
    return _export4(family, "oos3", pool, OOS_CASES, OOS3_SEED)


def score(family: str, *, oos: str = "") -> int:
    """`oos` is "" for calibration, else the out-of-sample file suffix ("oos" or "oos2")."""
    stem = f"{family}-{oos}" if oos else family
    cases = yaml.safe_load((OUT / f"{stem}-labels.yaml").read_text(encoding="utf-8"))
    unlabeled = [
        c["case"] for c in cases if str(c.get("label", "")).lower() not in {"pass", "fail"}
    ]
    if unlabeled:
        print(f"cases without a pass/fail label: {unlabeled}")
        return 2
    v4 = oos in ("cal4", "oos3")
    if oos:
        key = json.loads((OUT / f"{stem}-key.json").read_text(encoding="utf-8"))["cases"]
        for c in cases:
            c["run_id"] = key[str(c["case"])]
    needed = NEEDED if oos in ("", "cal4") else OOS_NEEDED
    tasks = {t.id: t for t in load_tasks(REPO / "tasks", role="grader", family=family)}
    api_key = _env().get("ANTHROPIC_API_KEY")
    judge = Judge(
        ledger=Ledger(REPO / "results" / "ledger.jsonl"),
        cache_dir=RUNS / "judge_cache",
        client=anthropic.Anthropic(api_key=api_key) if api_key else None,
    )
    agree = 0
    rows: list[dict[str, Any]] = []
    for c in cases:
        meta = json.loads((RUNS / f"{c['run_id']}.meta.json").read_text(encoding="utf-8"))
        task = tasks[c["task"]]
        if task.judge is None:
            raise SystemExit(f"{task.id} has no judge")
        js = judge.score(
            run_id=f"calibration:{c['run_id']}",
            rubric=(REPO / task.judge.rubric).read_text(encoding="utf-8"),
            task_prompt=_prompt(c["run_id"]),
            records=_evidence4(meta) if v4 else meta["context"]["judge_records"],
            output=meta["context"].get("final_text", ""),
            threshold=task.judge.threshold,
        )
        owner = str(c["label"]).lower() == "pass"
        agree += owner == js.passed
        rows.append(
            {
                "case": c["case"],
                "owner": c["label"],
                "judge": "pass" if js.passed else "fail",
                "judge_score": js.score,
                "agree": owner == js.passed,
            }
        )
        print(
            f"case {c['case']:>2}: owner {c['label']:<4} judge {'pass' if js.passed else 'fail'} "
            f"({js.score:.2f}) {'ok' if owner == js.passed else 'DISAGREE'}"
        )
    verdict = "PASS" if agree >= needed else "FAIL: revise the rubric and repeat calibration"
    (OUT / f"{stem}-agreement.json").write_text(
        json.dumps({"agree": agree, "of": len(cases), "needed": needed, "cases": rows}, indent=2),
        encoding="utf-8",
    )
    print(f"agreement {agree}/{len(cases)} (need {needed}): {verdict}")
    return 0 if agree >= needed else 1


if __name__ == "__main__":
    mode, fam = sys.argv[1], sys.argv[2]
    modes = {
        "export": lambda: export(fam),
        "score": lambda: score(fam),
        "oos-export": lambda: oos_export(fam),
        "oos-score": lambda: score(fam, oos="oos"),
        "oos2-export": lambda: oos2_export(fam),
        "oos2-score": lambda: score(fam, oos="oos2"),
        "cal4-export": lambda: cal4_export(fam),
        "cal4-score": lambda: score(fam, oos="cal4"),
        "oos3-export": lambda: oos3_export(fam),
        "oos3-score": lambda: score(fam, oos="oos3"),
    }
    if mode not in modes:
        sys.exit(f"unknown mode {mode!r}; one of {', '.join(modes)}")
    sys.exit(modes[mode]())
