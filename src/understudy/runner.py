"""One graded task run, end to end (SPEC §3.1 step 5, §5.4).

residue scan -> fixtures -> agent loop -> grade -> cleanup -> residue scan.

- A run never starts on a dirty PDI: anything the integration user created since the
  clean point fails the run as `harness_error` before any write.
- The cleanup window starts a margin before the run (the local and PDI clocks can
  differ by seconds); the pre-run residue scan guarantees nothing else is in it.
- A skill used on a **test** task must pass the leak check first (SPEC §7.4).
- A 401 from the PDI (`PdiAuthStop`) is never caught here: it ends the whole batch.
"""

from __future__ import annotations

import hashlib
import time
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from understudy.distill.leakcheck import scan as leak_scan
from understudy.grading.checks import JudgeScore, grade
from understudy.grading.evidence import judge_evidence, read_events
from understudy.ledger import Ledger
from understudy.loop import Limits, Outcome, run_episode
from understudy.models.base import ModelAdapter
from understudy.pdi.cleanup import (
    COLLATERAL_TABLES,
    FAMILY_TABLES,
    STAMP,
    clean,
    collateral,
    scan,
)
from understudy.pdi.client import PdiClient, PdiError
from understudy.power import PowerReader, PowerSampler
from understudy.prompts import TEMPLATE_VERSION, build_system, sha256
from understudy.tasks.fixtures import RunContext, TemplateError, create_fixtures
from understudy.tasks.schema import Task
from understudy.tools.mcp_client import ServerSpec, open_session
from understudy.tools.subset import FAMILIES
from understudy.trace import Redactor, RunMeta, TraceWriter

CLEANUP_MARGIN = timedelta(minutes=2)
READ_SKILL_DESCRIPTION = (
    "Returns the skill for this kind of task: the steps, the required fields, the common "
    "errors and the order of tool calls. Read it before you start."
)
Role = Literal["teacher", "student", "ceiling"]
# (task, prompt the model saw, its final message, the judge's evidence) -> score
JudgeFn = Callable[[Task, str, str, dict[str, Any]], JudgeScore | None]


@dataclass(frozen=True)
class Skill:
    text: str
    version: str  # e.g. "v1", "hand"

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class RunSetup:
    run_id: str
    task: Task
    model: str
    role: Role
    condition: str
    skill: Skill | None
    server: ServerSpec
    trace_dir: Path
    redactor: Redactor
    clean_point_utc: str
    harness_commit: str | None = None
    allow: list[str] | None = None  # tool allow-list; None = the family's (tests use the mock's)
    full_catalogue: bool = False  # ablation A1: every tool the server registers
    skill_as_tool: bool = False  # ablation A3: the skill comes from a read_skill tool
    tool_set: str = "family"  # recorded in meta; "record" = ablation A5 (allow is the list)
    limits: Limits = field(default_factory=Limits)
    power: PowerReader | None = None  # local models: GPU power reading for Wh (SPEC §8.3)
    extra_settings: dict[str, Any] = field(default_factory=dict[str, Any])  # recorded in meta


class CollateralChange(RuntimeError):
    """The run changed records that existed before it. Its result stands, but the batch must
    stop until the owner has repaired the PDI (cleanup can't undo it)."""


class LeakError(RuntimeError):
    """The skill contains test-task material; it may not be used on test tasks."""


def check_skill_for_leaks(
    skill: Skill, family_tasks: list[Task], public: frozenset[str] = frozenset()
) -> None:
    train = [t for t in family_tasks if t.split == "train"]
    test = [t for t in family_tasks if t.split == "test"]
    hits = leak_scan(skill.text, test, train, public)
    if hits:
        raise LeakError(
            f"skill {skill.version} has {len(hits)} leak(s); run `understudy leakcheck`"
        )


def _utc_minus(stamp: str, delta: timedelta) -> str:
    return (datetime.strptime(stamp, STAMP).replace(tzinfo=UTC) - delta).strftime(STAMP)


async def run_task(
    setup: RunSetup,
    *,
    adapter: ModelAdapter,
    pdi: PdiClient,
    ledger: Ledger,
    judge: JudgeFn | None = None,
) -> RunMeta:
    task = setup.task
    tables = FAMILY_TABLES[task.family]
    # Ablations A1 (every tool) and A5 (generic `table_create`/`table_update`) let a model write
    # to another family's tables (an A1 F3 run built a catalog item; an A5 F2 run created two
    # incidents, found in M16), so scan, clean and watch all of them, once each.
    cross_family = setup.full_catalogue or setup.tool_set == "record"
    if cross_family:
        tables = tuple(dict.fromkeys(t for ts in FAMILY_TABLES.values() for t in ts))
    trace = TraceWriter(setup.trace_dir, setup.run_id, setup.redactor)
    in_prompt = setup.skill is not None and not setup.skill_as_tool
    system = build_system(setup.skill.text if setup.skill and in_prompt else None, task.family)
    allow = setup.allow if setup.allow is not None else list(FAMILIES[task.family].tools)
    if setup.full_catalogue:
        allow = ["*"]  # recorded as such; the trace's start event lists the tools offered
    started = time.time()
    meta = RunMeta(
        run_id=setup.run_id,
        task_id=task.id,
        split=task.split,
        family=task.family,
        model=setup.model,
        role=setup.role,
        condition=setup.condition,
        skill_version=setup.skill.version if setup.skill else None,
        skill_sha256=setup.skill.sha256 if setup.skill else None,
        system_prompt_sha256=sha256(system),
        tool_subset=allow,
        tool_subset_sha256=sha256("\n".join(allow)),
        tool_server=setup.server.label,
        tool_server_version=setup.server.version,
        harness_commit=setup.harness_commit,
        settings={
            **adapter.settings,
            **setup.extra_settings,
            "template": TEMPLATE_VERSION,
            "tool_set": "full" if setup.full_catalogue else setup.tool_set,
            "skill_delivery": "tool" if setup.skill_as_tool else "prompt",
        },
        limits=asdict(setup.limits),
        started_at=started,
    )

    def done(status: Any, detail: str | None) -> RunMeta:
        meta.status, meta.status_detail, meta.ended_at = status, detail, time.time()
        trace.write_meta(meta)
        return meta

    residue = scan(pdi, tables, setup.clean_point_utc)
    if residue:
        return done("harness_error", f"dirty PDI: {len(residue)} record(s) since the clean point")

    window_start = _utc_minus(datetime.now(UTC).strftime(STAMP), CLEANUP_MARGIN)
    ctx = RunContext(tag=setup.run_id[-6:])
    status: Any = "harness_error"
    detail: str | None = "did not finish"
    try:
        try:
            create_fixtures(pdi, task, ctx)
            prompt = ctx.fill(task.prompt)
        except (PdiError, TemplateError) as exc:
            detail = f"fixtures: {exc}"
        else:
            meta.context = {
                "tag": ctx.tag,
                "fixtures": ctx.fixtures,
                "window_start_utc": window_start,
            }
            sampler = PowerSampler(setup.power) if setup.power else None
            with sampler or nullcontext():
                outcome = await _episode(setup, adapter, ledger, trace, system, prompt, allow)
            status, detail = outcome.status, outcome.detail
            meta.totals = {
                "turns": outcome.turns,
                "usage": outcome.usage,
                "usd": round(outcome.usd, 6),
                "wall_s": outcome.wall_s,
                "tool_stats": outcome.tool_stats,
                "context_overflow": outcome.context_overflow,
                "gpu": sampler.summary() if sampler else None,
            }
            if outcome.status != "harness_error":
                judged: JudgeScore | None = None
                if task.judge is not None:
                    # Saved before cleanup deletes them, so the note can be judged (or
                    # hand-labelled for calibration) later from exactly what was on the PDI.
                    records = {
                        t: pdi.query(t, ctx.fill(q), limit=5, display=True)
                        for t, q in task.judge.context_query.items()
                    }
                    meta.context["judge_records"] = records
                    # Raw values too (UTC times, choice values): judge-v4 shows both.
                    meta.context["judge_records_raw"] = {
                        t: pdi.query(t, ctx.fill(q), limit=5)
                        for t, q in task.judge.context_query.items()
                    }
                    meta.context["final_text"] = outcome.final_text
                    if judge is not None:
                        evidence = judge_evidence(meta.context, read_events(trace.events_path))
                        judged = judge(task, prompt, outcome.final_text, evidence)
                g = grade(task, pdi, ctx, judged)
                meta.grade = {
                    "success": g.success,
                    "partial": g.partial,
                    "checks": [asdict(c) for c in g.checks],
                    "judge": asdict(g.judge) if g.judge else None,
                }
    except BaseException as exc:
        # A crash (or Ctrl-C) still leaves a record: the run is listed, never silently lost.
        done("harness_error", f"crashed: {type(exc).__name__}: {str(exc)[:300]}")
        raise
    finally:
        removed = clean(pdi, tables, window_start, dry_run=False)
        left = scan(pdi, tables, setup.clean_point_utc)
        meta.totals = {**meta.totals, "cleaned": len(removed), "residue_after": len(left)}
        trace.event("cleanup", removed=len(removed), residue_after=len(left))
        if meta.status is not None:  # crashed: add the cleanup counts to the written record
            trace.write_meta(meta)

    if left:
        status, detail = (
            "harness_error",
            f"cleanup left {len(left)} record(s); fix before more runs",
        )
    watched = (
        tuple(dict.fromkeys(t for ts in COLLATERAL_TABLES.values() for t in ts))
        if cross_family
        else COLLATERAL_TABLES.get(task.family, ())
    )
    changed = collateral(pdi, watched, window_start)
    meta.totals = {
        **meta.totals,
        "collateral": [{"table": r.table, "sys_id": r.sys_id} for r in changed],
    }
    done(status, detail)
    if changed:
        trace.event("collateral", records=meta.totals["collateral"])
        raise CollateralChange(
            f"{setup.run_id} changed {len(changed)} record(s) that existed before it "
            f"({', '.join(sorted({r.table for r in changed}))}): repair the PDI before more runs"
        )
    return meta


async def _episode(
    setup: RunSetup,
    adapter: ModelAdapter,
    ledger: Ledger,
    trace: TraceWriter,
    system: str,
    prompt: str,
    allow: list[str],
) -> Outcome:
    local: dict[str, tuple[str, str]] = {}
    if setup.skill is not None and setup.skill_as_tool:
        local["read_skill"] = (READ_SKILL_DESCRIPTION, setup.skill.text.strip())
    async with open_session(
        setup.server, None if setup.full_catalogue else allow, local_tools=local
    ) as session:
        return await run_episode(
            run_id=setup.run_id,
            adapter=adapter,
            session=session,
            system=system,
            prompt=prompt,
            trace=trace,
            limits=setup.limits,
            ledger=ledger,
        )
