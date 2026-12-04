"""`understudy doctor | grade | clean | leakcheck | report` (SPEC §2.3).

Kept apart from `cli.py` so the run command stays readable. Every PDI request goes
through the host-locked `PdiClient`; one 401 stops everything (CLAUDE.md).
"""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import asdict, replace
from pathlib import Path
from typing import Annotated, Any, cast

import anthropic
import typer
import yaml

from understudy.distill.leakcheck import scan
from understudy.grading.checks import JudgeScore
from understudy.grading.evidence import has_note, judge_evidence, read_events
from understudy.grading.judge import NO_NOTE, Judge
from understudy.ledger import TOTAL_CAP_USD, Ledger
from understudy.loop import Limits
from understudy.pdi.cleanup import FAMILY_TABLES, CleanPoint, clean, now_utc
from understudy.pdi.client import PdiAuthStop, PdiClient, PdiError
from understudy.report.aggregate import (
    ablation_markdown,
    ablation_rows,
    exact_only_note,
    harness_errors,
    judge_checks,
    judge_pending,
    load_rows,
    skill_effect,
    summarise,
    unrecorded_runs,
    write_csv,
)
from understudy.report.charts import headline_pair
from understudy.settings import SettingsError, check_pdi_url, load_env
from understudy.tasks.loader import TaskError, get_task, load_tasks
from understudy.variants import HEADLINE_CTX, Variant, variant_of

REPO = Path(__file__).resolve().parents[2]
RUNS = REPO / "runs"
TASKS = REPO / "tasks"
RESULTS = REPO / "results"
LEDGER = RESULTS / "ledger.jsonl"
CLEAN_POINT = RUNS / "clean_point.json"
STUDENTS = ("gemma4:12b", "qwen3.5:9b", "qwen3.5:4b")
ENV_NAMES = (
    "SN_INSTANCE_URL",
    "SN_ALLOWED_HOST",
    "SN_USERNAME",
    "SN_PASSWORD",
    "SWITCHBOARD_BIN",
    "ANTHROPIC_API_KEY",
)


def _env() -> dict[str, str]:
    path = REPO / ".env"
    return load_env(path) if path.exists() else {}


_failures: list[str] = []


def _anthropic_client(env: dict[str, str]) -> anthropic.Anthropic:
    """The judge's client, with the key from .env (the environment may not have it)."""
    key = env.get("ANTHROPIC_API_KEY")
    return anthropic.Anthropic(api_key=key) if key else anthropic.Anthropic()


def _line(status: str, what: str, detail: str = "") -> None:
    if status == "FAIL":
        _failures.append(what)
    typer.echo(f"[{status:<4}] {what}" + (f": {detail}" if detail else ""))


def register(app: typer.Typer) -> None:
    app.command()(doctor)
    app.command(name="grade")(grade_run)
    app.command(name="clean")(clean_cmd)
    app.command()(leakcheck)
    app.command()(report)
    app.command()(distill)


def doctor() -> None:
    """Check the environment: .env (names only), Ollama, VRAM, switchboard, PDI, budget.

    Exits non-zero if any check FAILs, so `understudy doctor && understudy run ...` is safe.
    """
    _failures.clear()
    env = _env()
    for name in ENV_NAMES:
        _line(
            "PASS" if env.get(name) else "FAIL",
            f".env {name}",
            "set" if env.get(name) else "missing",
        )
    try:
        check_pdi_url(env.get("SN_INSTANCE_URL", ""), env.get("SN_ALLOWED_HOST", ""))
        _line("PASS", "PDI host lock")
    except SettingsError as exc:
        _line("FAIL", "PDI host lock", str(exc))

    try:
        import ollama

        have = {m.model for m in ollama.Client().list().models}
        for m in STUDENTS:
            _line(
                "PASS" if m in have else "FAIL",
                f"Ollama model {m}",
                "pulled" if m in have else "missing",
            )
    except Exception as exc:  # any failure here means "not reachable"
        _line("FAIL", "Ollama", f"not reachable ({type(exc).__name__})")

    if shutil.which("nvidia-smi"):
        out = (
            subprocess.run(
                [  # noqa: S607 - nvidia-smi on PATH (checked with shutil.which above)
                    "nvidia-smi",
                    "--query-gpu=memory.used,memory.total",
                    "--format=csv,noheader,nounits",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            .stdout.strip()
            .split(",")
        )
        used = int(out[0]) if out and out[0].strip().isdigit() else -1
        _line(
            "PASS" if 0 <= used <= 1536 else "WARN",
            "GPU memory in use",
            f"{used} MiB (close GPU apps if > 1536)",
        )

    sb = Path(env.get("SWITCHBOARD_BIN", ""))
    _line(
        "PASS" if sb.is_file() else "FAIL",
        "switchboard build",
        str(sb) if sb.is_file() else "not found",
    )

    try:
        with PdiClient(env) as pdi:
            n = pdi.count("sys_user", f"user_name={pdi.user}")
            _line("PASS" if n == 1 else "FAIL", "PDI read (own sys_user record)", f"{n} found")
    except PdiAuthStop as exc:
        _line("FAIL", "PDI", f"{exc}. Not retrying; check the credentials.")
    except (PdiError, SettingsError, OSError) as exc:
        _line("FAIL", "PDI", str(exc)[:200])

    spent = Ledger(LEDGER).spent()
    _line(
        "PASS" if spent < TOTAL_CAP_USD else "FAIL",
        "Anthropic budget",
        f"${spent:.4f} of ${TOTAL_CAP_USD:.2f}",
    )
    if _failures:
        typer.echo(f"{len(_failures)} check(s) failed", err=True)
        raise typer.Exit(1)


def grade_run(
    run_id: Annotated[str | None, typer.Argument(help="A run id under runs/.")] = None,
    pending: Annotated[
        bool, typer.Option("--pending", help="Judge every test run that has no judge result yet.")
    ] = False,
    allow_paid: Annotated[
        bool, typer.Option("--allow-paid", help="Required with --pending (spends money).")
    ] = False,
) -> None:
    """Re-judge finished runs from their saved evidence and update their stored grades.

    The deterministic checks ran against the PDI before cleanup deleted the run's records,
    so their stored results are kept; the judge is re-run on the records saved with the
    run (cached, so an unchanged rubric costs nothing).
    """
    if (run_id is None) != pending:
        raise typer.BadParameter("give a run id or --pending")
    if run_id is not None:
        typer.echo(json.dumps(_judge_stored(run_id), indent=2))
        return
    todo = _pending_runs()
    if not allow_paid:
        raise typer.BadParameter(
            f"{len(todo)} run(s) to judge; pass --allow-paid after the owner's OK"
        )
    ledger = Ledger(LEDGER)
    before = ledger.spent()
    for i, rid in enumerate(todo, 1):
        g = _judge_stored(rid)
        typer.echo(f"{i}/{len(todo)} {rid} success={g['success']} partial={g['partial']}")
    typer.echo(f"judged {len(todo)} run(s), ${ledger.spent() - before:.4f}")


def _pending_runs() -> list[str]:
    out: list[str] = []
    for path in sorted(RUNS.glob("*.meta.json")):
        meta: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        counted = meta.get("status") != "harness_error" and meta.get("split") == "test"
        if counted and judge_pending(meta):
            out.append(meta["run_id"])
    return out


def _judge_stored(run_id: str) -> dict[str, Any]:
    meta_path = RUNS / f"{run_id}.meta.json"
    if not meta_path.exists():
        raise typer.BadParameter(f"no run {run_id}")
    meta: dict[str, Any] = json.loads(meta_path.read_text(encoding="utf-8"))
    try:
        task = get_task(TASKS, meta["task_id"], role="grader")
    except TaskError as exc:
        raise typer.BadParameter(str(exc)) from exc
    old = meta.get("grade")
    ctx = meta.get("context", {})
    if old is None or task.judge is None or "judge_records" not in ctx:
        raise typer.BadParameter("nothing to re-grade: no stored grade, judge or saved evidence")
    evidence = judge_evidence(ctx, read_events(RUNS / f"{run_id}.jsonl"))
    js = NO_NOTE
    if has_note(evidence):
        js = Judge(
            ledger=Ledger(LEDGER), cache_dir=RUNS / "judge_cache", client=_anthropic_client(_env())
        ).score(
            run_id=run_id,
            rubric=(REPO / task.judge.rubric).read_text(encoding="utf-8"),
            task_prompt=_start_prompt(RUNS / f"{run_id}.jsonl") or task.prompt,
            records=evidence,
            output=ctx.get("final_text", ""),
            threshold=task.judge.threshold,
        )
    checks = old["checks"]
    total = sum(c["weight"] for c in checks) + task.judge.weight
    earned = sum(c["weight"] for c in checks if c["passed"]) + task.judge.weight * js.score
    meta["grade"] = {
        "success": all(c["passed"] for c in checks) and js.passed,
        "partial": round(earned / total, 4),
        "checks": checks,
        "judge": asdict(js),
    }
    meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    return cast(dict[str, Any], meta["grade"])


def _start_prompt(events: Path) -> str:
    for line in events.read_text(encoding="utf-8").splitlines():
        e = json.loads(line)
        if e.get("kind") == "start":
            return str(e.get("prompt", ""))
    return ""


def clean_cmd(
    family: Annotated[str, typer.Option(help="Family whose tables to scan.")],
    yes: Annotated[
        bool, typer.Option("--yes", help="Delete what is listed (default: list only).")
    ] = False,
    init: Annotated[
        bool, typer.Option("--init", help="Set the clean point to now; delete nothing.")
    ] = False,
) -> None:
    """List (or with --yes delete) records the integration user created since the clean point."""
    if family not in FAMILY_TABLES:
        raise typer.BadParameter(f"family must be one of {', '.join(FAMILY_TABLES)}")
    point = CleanPoint(CLEAN_POINT)
    if init:
        point.set(now_utc())
        typer.echo(f"clean point set to {point.read()} UTC")
        return
    since = point.read()
    if since is None:
        raise typer.BadParameter(
            "no clean point yet: run `understudy clean --family F --init` first"
        )
    with PdiClient(_env()) as pdi:
        found = clean(pdi, FAMILY_TABLES[family], since, dry_run=not yes)
    for r in found:
        typer.echo(f"{'deleted' if yes else 'would delete'} {r.table} {r.sys_id} ({r.label})")
    typer.echo(
        f"{len(found)} record(s) since {since} UTC"
        + ("" if yes else " (dry run; pass --yes to delete)")
    )


def _public_values(path: Path) -> frozenset[str]:
    """Platform vocabulary a skill may name (a YAML list); empty if the file is absent."""
    if not path.exists():
        return frozenset()
    data: object = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise typer.BadParameter(f"{path} must be a YAML list")
    return frozenset(str(v) for v in cast(list[object], data))


def leakcheck(
    family: Annotated[str, typer.Option(help="Family, e.g. F1-incident.")],
    skill: Annotated[Path, typer.Option(help="Path to the SKILL.md to check.")],
) -> None:
    """Fail (exit 1) if the skill contains test-task text or values (SPEC 7.4)."""
    tasks = load_tasks(TASKS, role="leakcheck", family=family)
    train = [t for t in tasks if t.split == "train"]
    test = [t for t in tasks if t.split == "test"]
    public = _public_values(TASKS / family / "public_values.yaml")
    hits = scan(skill.read_text(encoding="utf-8"), test, train, public)
    for h in hits:
        typer.echo(f"LEAK {h.kind} {h.task_id}: {h.text}")
    typer.echo(f"{len(hits)} leak(s) in {skill} against {len(test)} test task(s)")
    if hits:
        raise typer.Exit(1)


ABLATION_EXACT_NOTE = (
    "exact checks only (ablation run; the judge was run on headline runs only); "
    "success is an upper bound on the SPEC 5.1 success rate"
)


def report(
    exact_only: Annotated[
        bool,
        typer.Option(
            "--exact-only",
            help="After a failed judge check: grade from the deterministic checks only.",
        ),
    ] = False,
) -> None:
    """Aggregate graded **test** runs into results/ (CSV + headline charts).

    Harness errors are listed, not counted. No summary or chart is written while any run
    still waits for its judge result: its success value isn't final. If the judge failed
    its latest out-of-sample check, only `--exact-only` reports (SPEC §5.3).
    """
    checks = judge_checks(RESULTS / "calibration")
    judge_failed = bool(checks) and not checks[-1].passed
    if exact_only and not judge_failed:
        raise typer.BadParameter("--exact-only is only for a failed judge check (SPEC 5.3)")
    if judge_failed and not exact_only:
        typer.echo(
            "the judge failed its latest out-of-sample check: no judge-based report; "
            "use --exact-only",
            err=True,
        )
        raise typer.Exit(1)
    note = exact_only_note(checks) if exact_only else None
    all_rows = [r for r in load_rows(RUNS, exact_only=note) if r.split == "test"]
    abl_basis = all_rows
    if note is None:
        # Ablation runs on judged tasks (F1: A1-A4, A6) were never judged (the owner's spend
        # OK covered the headline runs, M16): they are graded from the exact checks and say so,
        # and the ablation tables compare them with the headline arm on the same basis.
        exact = {r.run_id: r for r in load_rows(RUNS, exact_only=ABLATION_EXACT_NOTE)}
        all_rows = [
            exact[r.run_id] if r.judge_pending and r.variant != "headline" else r for r in all_rows
        ]
        abl_basis = [exact[r.run_id] for r in all_rows]
    # Ablation variants (other turn limit, context, thinking, tool set, skill delivery) are
    # reported apart in ablations.md; the headline never includes them (SPEC §9.4).
    rows = [r for r in all_rows if r.variant == "headline"]
    summaries = summarise(rows)
    test_ids = {t.id for t in load_tasks(TASKS, role="grader") if t.split == "test"}
    host = _env().get("SN_ALLOWED_HOST")
    failed = [  # an error message can name the PDI, and results/ is committed
        replace(f, detail=f.detail.replace(host, "<pdi>")) if host else f
        for f in harness_errors(RUNS) + unrecorded_runs(RUNS, test_ids)
    ]
    write_csv(RESULTS / "runs.csv", all_rows)
    abl = ablation_rows(abl_basis)
    write_csv(RESULTS / "ablations.csv", abl)
    (RESULTS / "ablations-tables.md").write_text(ablation_markdown(abl), encoding="utf-8")
    write_csv(RESULTS / "harness_errors.csv", failed)
    typer.echo(
        f"{len(rows)} graded test run(s), {len(summaries)} model x condition group(s), "
        f"{len(failed)} harness error(s)"
    )
    waiting = sum(r.judge_pending and r.status != "harness_error" for r in all_rows)
    if waiting:
        typer.echo(
            f"{waiting} run(s) have no judge result: run `understudy grade --pending` first",
            err=True,
        )
        raise typer.Exit(1)
    write_csv(RESULTS / "summary.csv", summaries)
    if note:
        typer.echo(note.upper())
    for s in summaries:
        typer.echo(
            f"{s.model:<16} {s.condition:<4} {s.successes}/{s.runs} runs, rate {s.rate:.0%} "
            f"[{s.wilson_lo:.0%}, {s.wilson_hi:.0%}], partial {s.mean_partial:.2f}, "
            f"context overflows {s.context_overflows}"
        )
    for model in STUDENTS:
        mean, lo, hi, n = skill_effect(rows, model)
        if n:
            typer.echo(
                f"skill effect {model}: {mean:+.2f} (95% CI {lo:+.2f} to {hi:+.2f}, {n} tasks)"
            )
    if any(s.model in STUDENTS for s in summaries):
        n_tasks = max(s.tasks for s in summaries)
        last = checks[-1] if checks else None
        agreed = f" (agreed with the owner on {last.agree}/{last.of} fresh cases)" if last else ""
        subtitle = (
            f"Incident work notes graded by an LLM judge{agreed}; the rest by exact checks.\n"
            f"{n_tasks} held-out tasks, 3 runs each (Opus 2). 95% Wilson intervals, "
            "optimistic: repeats aren't independent."
        )
        title = None
        if exact_only:
            title = "Held-out task success, exact checks only"
            scores = " and ".join(f"{c.agree}/{c.of}" for c in checks)
            subtitle = (
                "Note quality isn't graded, so these are upper bounds on full success.\n"
                f"The LLM judge failed both fresh checks (agreed on {scores}; needed "
                f"{checks[-1].needed}).\n"
                f"{n_tasks} held-out tasks, 3 runs each (Opus 2). 95% Wilson intervals, "
                "optimistic: repeats aren't independent."
            )
        for p in headline_pair(summaries, RESULTS, subtitle=subtitle, title=title):
            typer.echo(f"wrote {p}")


def run_tasks(
    *,
    selection: str,
    model: str,
    condition: str,
    skill_path: Path | None,
    skill_version: str | None,
    repeats: int,
    num_ctx: int,
    think: bool | None,
    run_cap: float,
    use_judge: bool = True,
    max_turns: int = 30,
    tools: str = "family",
    skill_delivery: str = "prompt",
) -> None:
    """Graded runs: each task x repeats, through switchboard on the PDI (SPEC §3.1, §5.4)."""
    import functools
    import secrets
    import time

    import anyio

    # local imports: cli imports this module
    from understudy.cli import git_commit, git_state, make_adapter, source_sha256
    from understudy.ledger import PRICES
    from understudy.power import read_gpu_watts
    from understudy.runner import (
        CollateralChange,
        LeakError,
        RunSetup,
        Skill,
        check_skill_for_leaks,
        run_task,
    )
    from understudy.tasks.schema import Task
    from understudy.tools.mcp_client import switchboard_server
    from understudy.tools.subset import FAMILIES, record_level
    from understudy.trace import Redactor

    if tools not in {"family", "full", "record"} or skill_delivery not in {"prompt", "tool"}:
        raise typer.BadParameter(
            "--tools is family|full|record and --skill-delivery is prompt|tool"
        )
    if skill_delivery == "tool" and condition == "C0":
        raise typer.BadParameter("--skill-delivery tool needs a skill condition")
    variant = Variant(
        max_turns=max_turns,
        num_ctx=HEADLINE_CTX if model in PRICES else num_ctx,
        think=think,
        tool_set=tools,
        skill_delivery=skill_delivery,
    )
    # A5 (record-level tools) is the one ablation that also runs on the paid model (SPEC §9.4).
    if model in PRICES and variant.label not in {"headline", "record-catalogue"}:
        raise typer.BadParameter("ablation variants are for the local students only")
    if condition not in {"C0", "C1", "C2", "C3", "CEIL"}:
        raise typer.BadParameter("--condition must be C0, C1, C2, C3 or CEIL")
    if (condition in {"C0", "CEIL"}) != (skill_path is None):
        raise typer.BadParameter("C0 and CEIL runs take no --skill; C1/C2/C3 runs need one")
    skill = None
    if skill_path is not None:
        if not skill_version:
            raise typer.BadParameter("--skill needs --skill-version (e.g. v1, hand)")
        skill = Skill(skill_path.read_text(encoding="utf-8"), skill_version)

    env = _env()
    every = load_tasks(TASKS, role="grader")
    if selection in FAMILIES:
        chosen = [t for t in every if t.family == selection]
    else:
        ids = [s.strip() for s in selection.split(",") if s.strip()]
        chosen = [get_task(TASKS, i, role="grader") for i in ids]
    if not chosen:
        raise typer.BadParameter(f"no tasks match {selection!r}")
    families = {t.family for t in chosen}
    if tools == "record" and families != {"F2-catalog"}:
        raise typer.BadParameter("--tools record is for F2 tasks only (ablation A5)")
    paid = model in PRICES
    if condition == "CEIL" and (not paid or any(t.split != "test" for t in chosen)):
        raise typer.BadParameter("CEIL is the paid model on test tasks only")
    if condition == "C0" and paid and any(t.split == "test" for t in chosen):
        raise typer.BadParameter("the paid model's no-skill test condition is CEIL")
    if skill is not None and any(t.split == "test" for t in chosen):
        try:
            for fam in families:
                check_skill_for_leaks(
                    skill,
                    [t for t in every if t.family == fam],
                    _public_values(TASKS / fam / "public_values.yaml"),
                )
        except LeakError as exc:
            raise typer.BadParameter(str(exc)) from exc

    since = CleanPoint(CLEAN_POINT).read()
    if since is None:
        raise typer.BadParameter(
            "no clean point: check the PDI is clean, then `understudy clean --family F --init`"
        )
    secrets_list = [env[v] for v in ("SN_PASSWORD", "ANTHROPIC_API_KEY") if env.get(v)]
    sb_dir = Path(env["SWITCHBOARD_BIN"]).resolve().parents[1]
    sb_version, harness = git_commit(sb_dir), git_state(REPO)
    extra = {"harness_src_sha256": source_sha256(REPO)}
    counted = counted_cells(RUNS, model, condition, skill.sha256 if skill else None, variant)
    digest = None if paid else _load_student(model, num_ctx)
    ledger = Ledger(LEDGER, per_run_cap=run_cap)

    judge_client = _anthropic_client(env)
    with PdiClient(env) as pdi:

        def judge_fn(
            task: Task, prompt: str, final: str, records: dict[str, Any]
        ) -> JudgeScore | None:
            if task.judge is None:
                return None
            if not has_note(records):
                return NO_NOTE
            return Judge(ledger=ledger, cache_dir=RUNS / "judge_cache", client=judge_client).score(
                run_id=task.id,
                rubric=(REPO / task.judge.rubric).read_text(encoding="utf-8"),
                task_prompt=prompt,
                records=records,
                output=final,
                threshold=task.judge.threshold,
            )

        for task in chosen:
            role = ("teacher" if task.split == "train" else "ceiling") if paid else "student"
            tiers = tuple(task.tiers) or FAMILIES[task.family].tiers
            for repeat in range(1, repeats + 1):
                # A test cell (task x seed) that already counts is never run again.
                if task.split == "test" and counted.get(task.id, set()) >= {repeat}:
                    typer.echo(f"skip {task.id} repeat {repeat}: already has a counted run")
                    continue
                seed = 1 if paid else repeat  # SPEC §10.3: repeat i uses seed i
                run_id = (
                    f"{time.strftime('%Y%m%d-%H%M%S')}-{task.id}-{model.replace(':', '_')}"
                    f"-{condition}-{secrets.token_hex(2)}"
                )
                setup = RunSetup(
                    run_id=run_id,
                    task=task,
                    model=model,
                    role=role,
                    condition=condition,
                    skill=skill,
                    server=switchboard_server(env, tiers, version=sb_version),
                    trace_dir=RUNS,
                    redactor=Redactor(secrets_list),
                    clean_point_utc=since,
                    harness_commit=harness,
                    power=None if paid else read_gpu_watts,
                    extra_settings={**extra, "repeat": repeat},
                    limits=Limits(max_turns=max_turns),
                    full_catalogue=tools == "full",
                    skill_as_tool=skill_delivery == "tool",
                    tool_set="record" if tools == "record" else "family",
                    allow=record_level(task.family) if tools == "record" else None,
                )
                try:
                    meta = anyio.run(
                        functools.partial(
                            run_task,
                            setup,
                            adapter=make_adapter(
                                model, env, num_ctx, think, seed=seed, digest=digest
                            ),
                            pdi=pdi,
                            ledger=ledger,
                            judge=judge_fn if use_judge else None,
                        )
                    )
                except PdiAuthStop as exc:
                    typer.echo(f"STOP: {exc}", err=True)
                    raise typer.Exit(3) from exc
                except CollateralChange as exc:  # the run record is written and counts
                    typer.echo(f"STOP: {exc}", err=True)
                    raise typer.Exit(4) from exc
                g = meta.grade or {}
                typer.echo(
                    f"{run_id}  {meta.status:<15} success={g.get('success')} "
                    f"partial={g.get('partial')} turns={meta.totals.get('turns')} "
                    f"usd={meta.totals.get('usd')} cleaned={meta.totals.get('cleaned')}"
                    + (f"  ({meta.status_detail})" if meta.status_detail else "")
                )
                if meta.status == "harness_error":
                    # Infrastructure failures (Ollama down, a model-load crash, a dirty PDI)
                    # repeat for every later run: stop and fix, then re-run (SPEC 5.1).
                    typer.echo("stopping the batch at the first harness_error", err=True)
                    raise typer.Exit(4)
    warn = ledger.warning()
    if warn:
        typer.echo(warn, err=True)


def counted_cells(
    runs_dir: Path,
    model: str,
    condition: str,
    skill_sha: str | None,
    variant: Variant | None = None,
) -> dict[str, set[int]]:
    """Per task, the repeat numbers that already have a counted (non-harness_error) test
    run for this model, condition, skill **and variant** (turn limit, context size, thinking,
    tool set, skill delivery; default: the headline settings), so an ablation run is never
    skipped because a headline run exists, or the reverse. Runs from before repeats were
    recorded are only on train tasks, so they never appear here."""
    wanted = variant or Variant()
    out: dict[str, set[int]] = {}
    for path in runs_dir.glob("*.meta.json"):
        meta: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        if (
            meta.get("split") == "test"
            and meta.get("model") == model
            and meta.get("condition") == condition
            and meta.get("skill_sha256") == skill_sha
            and variant_of(meta) == wanted
            and meta.get("status") not in (None, "harness_error")
        ):
            repeat = int(meta.get("settings", {}).get("repeat", 0))
            out.setdefault(meta["task_id"], set()).add(repeat)
    return out


def _load_student(model: str, num_ctx: int) -> str | None:
    """Load the model before the batch, so no run pays the cold start (the first load from
    disk can take minutes of the 15-minute limit). Returns the model's digest (SPEC §10.1)."""
    import ollama

    client = ollama.Client()
    digest = next((m.digest for m in client.list().models if m.model == model), None)
    if digest is None:
        raise typer.BadParameter(f"{model} isn't pulled in Ollama")
    typer.echo(f"loading {model} ({digest[:12]}) ...")
    try:
        client.generate(model=model, prompt="", options={"num_ctx": num_ctx}, keep_alive="60m")
    except (ollama.ResponseError, ConnectionError, OSError) as exc:
        typer.echo(f"model load failed (restart Ollama): {str(exc)[:300]}", err=True)
        raise typer.Exit(4) from exc
    return digest


SKILL_NAMES = {
    "F1-incident": "incident-investigation",
    "F2-catalog": "catalog-item-build",
    "F3-business-rule": "business-rule-build",
    "F4-atf": "atf-test-build",
}
TEACHER_MODEL = "claude-opus-5-5"


def distill(
    family: Annotated[str, typer.Option(help="Family, e.g. F1-incident.")],
    version: Annotated[str, typer.Option(help="Skill version to write, e.g. v1.")] = "v1",
    limit: Annotated[int, typer.Option(help="Token limit for the skill (SPEC 7.2).")] = 1500,
    trim_draft: Annotated[
        Path | None,
        typer.Option(help="Finish from a saved draft: ask only for cuts (no traces re-sent)."),
    ] = None,
    estimate: Annotated[
        bool, typer.Option("--estimate", help="Count tokens and show the cost; spend nothing.")
    ] = False,
) -> None:
    """Distil the family's teacher train traces into skills/<family>/<version>/SKILL.md."""
    import datetime as dt

    from understudy.distill import distiller as d
    from understudy.ledger import cost_usd
    from understudy.models.base import Usage

    if family not in SKILL_NAMES:
        raise typer.BadParameter(f"no skill name for {family}")
    out_dir = REPO / "skills" / family / version
    if (out_dir / "SKILL.md").exists():
        raise typer.BadParameter(f"{out_dir} exists: versions are never edited, pick a new one")
    traces = d.collect(RUNS, TASKS, family, TEACHER_MODEL)
    if not traces:
        raise typer.BadParameter("no teacher traces on train tasks for this family")
    name = SKILL_NAMES[family]
    prompt = d.build_prompt(traces, name, limit)
    client = _anthropic_client(_env())
    messages: list[Any] = [{"role": "user", "content": prompt}]
    if trim_draft is not None:
        draft = trim_draft.read_text(encoding="utf-8").strip()
        messages = [
            {
                "role": "user",
                "content": (
                    "This SKILL.md is slightly over its size limit of "
                    f"{limit} tokens. Shorten it to well under the limit by cutting repetition "
                    "and prose. Keep the frontmatter, the five section headings, and every tool "
                    "name, argument name and query format exactly. Output only the file.\n\n"
                    + draft
                ),
            }
        ]
    n_in = client.messages.count_tokens(model=TEACHER_MODEL, messages=messages).input_tokens
    est = cost_usd(TEACHER_MODEL, Usage(input_tokens=n_in, output_tokens=8000))
    typer.echo(f"{len(traces)} trace(s): {', '.join(t.run_id for t in traces)}")
    typer.echo(f"prompt {n_in} tokens; estimated cost ~${est:.2f} (8K output tokens assumed)")
    if estimate:
        return

    ledger = Ledger(LEDGER)
    ledger.check_run_start()
    run_id = f"distill:{family}:{version}"
    spent = 0.0
    skill = ""
    problems: list[str] = []
    drafts = RUNS / "distill_drafts" / f"{family}-{version}"
    drafts.mkdir(parents=True, exist_ok=True)
    size = 0
    for attempt in (1, 2, 3):
        msg = client.messages.create(
            model=TEACHER_MODEL,
            max_tokens=16000,
            messages=messages,
            thinking={"type": "adaptive"},
            output_config={"effort": "high"},
            cache_control={"type": "ephemeral"},  # retries re-read the 58K-token prompt cheaply
        )
        usage = Usage(
            input_tokens=msg.usage.input_tokens,
            cache_read_tokens=msg.usage.cache_read_input_tokens or 0,
            cache_write_tokens=msg.usage.cache_creation_input_tokens or 0,
            output_tokens=msg.usage.output_tokens,
        )
        spent += ledger.record(run_id, TEACHER_MODEL, usage, spent)
        skill = d.strip_fences("".join(b.text for b in msg.content if b.type == "text"))
        problems = d.validate(skill, name)
        size = client.messages.count_tokens(
            model=TEACHER_MODEL, messages=[{"role": "user", "content": skill}]
        ).input_tokens
        (drafts / f"attempt{attempt}.md").write_text(skill + "\n", encoding="utf-8")
        if size > limit:
            cut = size - limit + limit // 10  # aim a tenth below the limit
            problems.append(
                f"it is {size} tokens; the limit is {limit}: remove about {cut} tokens "
                f"(about {int(cut * 0.72)} words) by cutting repetition and prose, keeping "
                "every tool name, argument name and query format"
            )
        typer.echo(
            f"attempt {attempt}: {size} tokens, ${spent:.4f} so far; "
            f"problems: {problems or 'none'} (draft saved)"
        )
        if not problems:
            break
        messages += [
            {"role": "assistant", "content": msg.content},
            {
                "role": "user",
                "content": "Fix these problems and output the whole file again: "
                + "; ".join(problems),
            },
        ]
    if problems:
        typer.echo(f"not written: {problems}", err=True)
        raise typer.Exit(1)

    tasks = load_tasks(TASKS, role="leakcheck", family=family)
    hits = scan(
        skill,
        [t for t in tasks if t.split == "test"],
        [t for t in tasks if t.split == "train"],
        _public_values(TASKS / family / "public_values.yaml"),
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "SKILL.md").write_text(skill + "\n", encoding="utf-8")
    provenance = {
        "family": family,
        "version": version,
        "created": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "distiller_model": TEACHER_MODEL,
        "prompt_version": d.PROMPT_VERSION,
        "prompt_template_sha256": d.sha256(d.PROMPT_PATH.read_text(encoding="utf-8")),
        "prompt_sha256": d.sha256(prompt),
        "trimmed_from_draft": (
            {
                "path": str(trim_draft.resolve().relative_to(REPO)),
                "sha256": d.sha256(trim_draft.read_text(encoding="utf-8")),
            }
            if trim_draft is not None
            else None
        ),
        "traces": [{"run_id": t.run_id, "task": t.task_id, "success": t.success} for t in traces],
        "skill_sha256": d.sha256(skill + "\n"),
        "skill_tokens": size,
        "token_limit": limit,
        "cost_usd": round(spent, 6),
        "leakcheck": {"passed": not hits, "hits": [h.__dict__ for h in hits]},
    }
    (out_dir / "PROVENANCE.json").write_text(json.dumps(provenance, indent=2), encoding="utf-8")
    typer.echo(
        f"wrote {out_dir / 'SKILL.md'} ({size} tokens, ${spent:.4f}); "
        f"leakcheck {'passed' if not hits else f'FAILED ({len(hits)} hits)'}"
    )
