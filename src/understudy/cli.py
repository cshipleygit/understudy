"""The `understudy` command line (SPEC §2.3). Subcommands arrive with their milestones."""

from __future__ import annotations

import hashlib
import json
import secrets
import subprocess
import time
from pathlib import Path
from typing import Annotated, Any

import anyio
import typer

from understudy import __version__
from understudy.ledger import PER_RUN_CAP_USD, PRICES, TOTAL_CAP_USD, BudgetError, Ledger
from understudy.loop import Limits, Outcome, run_episode
from understudy.models.anthropic_ import AnthropicAdapter
from understudy.models.base import ModelAdapter
from understudy.models.ollama_ import OllamaAdapter
from understudy.prompts import TEMPLATE_VERSION, build_system, sha256
from understudy.settings import SettingsError, check_pdi_url, load_env, require
from understudy.tools.mcp_client import ServerSpec, mock_server, open_session, switchboard_server
from understudy.tools.subset import FAMILIES
from understudy.trace import Redactor, RunMeta, TraceWriter

REPO = Path(__file__).resolve().parents[2]
RUNS = REPO / "runs"
LEDGER = REPO / "results" / "ledger.jsonl"
SECRET_VARS = ("SN_PASSWORD", "ANTHROPIC_API_KEY")

app = typer.Typer(
    name="understudy",
    help="Measure how much of a frontier model's ServiceNow skill transfers to small local models.",
    no_args_is_help=True,
    add_completion=False,
)


def _print_version(value: bool) -> None:
    if value:
        typer.echo(f"understudy {__version__}")
        raise typer.Exit


@app.callback()
def _root(
    version: Annotated[
        bool,
        typer.Option(
            "--version", callback=_print_version, is_eager=True, help="Print the version and exit."
        ),
    ] = False,
) -> None:
    """Measure how much of a frontier model's ServiceNow skill transfers to small local models."""


def git_commit(path: Path) -> str | None:
    res = subprocess.run(  # noqa: S603 - fixed argv, no shell
        ["git", "-C", str(path), "rev-parse", "--short", "HEAD"],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
    )
    return res.stdout.strip() or None


def git_state(path: Path) -> str | None:
    """The commit, marked `+dirty` when the code, tasks, rubrics or skills differ from it."""
    commit = git_commit(path)
    if commit is None:
        return None
    paths = ["src", "tasks", "rubrics", "skills"]
    res = subprocess.run(  # noqa: S603 - fixed argv, no shell
        ["git", "-C", str(path), "status", "--porcelain", "--", *paths],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
    )
    return f"{commit}+dirty" if res.stdout.strip() else commit


def source_sha256(root: Path) -> str:
    """Hash of the harness code and prompts, so a run is traceable even before a commit."""
    h = hashlib.sha256()
    for p in sorted((root / "src").rglob("*")):
        if p.suffix in {".py", ".md"}:
            h.update(p.relative_to(root).as_posix().encode())
            h.update(p.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def _env() -> dict[str, str]:
    path = REPO / ".env"
    return load_env(path) if path.exists() else {}


def make_adapter(
    model: str,
    env: dict[str, str],
    num_ctx: int,
    think: bool | None,
    *,
    seed: int = 1,
    digest: str | None = None,
) -> ModelAdapter:
    if model.startswith("claude-"):
        import anthropic

        key = env.get("ANTHROPIC_API_KEY")
        client = anthropic.AsyncAnthropic(api_key=key) if key else anthropic.AsyncAnthropic()
        return AnthropicAdapter(model, client=client)
    return OllamaAdapter(model, num_ctx=num_ctx, think=think, seed=seed, digest=digest)


@app.command()
def run(
    prompt: Annotated[str | None, typer.Option(help="Ad-hoc task text (no grading).")] = None,
    tasks: Annotated[
        str | None, typer.Option(help="Task ids (comma-separated) or a family, e.g. F1-incident.")
    ] = None,
    condition: Annotated[str, typer.Option(help="C0 (no skill), C1, C2, C3 or CEIL.")] = "C0",
    skill: Annotated[Path | None, typer.Option(help="SKILL.md for C1/C2/C3.")] = None,
    skill_version: Annotated[str | None, typer.Option(help="e.g. v1 or hand.")] = None,
    repeats: Annotated[int, typer.Option(min=1, max=10, help="Runs per task.")] = 1,
    model: Annotated[str, typer.Option(help="Ollama tag or Claude model id.")] = "gemma4:12b",
    server: Annotated[str, typer.Option(help="mock or switchboard.")] = "mock",
    family: Annotated[str | None, typer.Option(help="Tool subset + tiers (switchboard).")] = None,
    num_ctx: Annotated[int, typer.Option(help="Ollama context size.")] = 32768,
    think: Annotated[bool | None, typer.Option(help="Ollama thinking (default: model's).")] = None,
    max_turns: Annotated[
        int, typer.Option(min=1, help="Model-turn limit (30 = headline; others are ablation A6).")
    ] = 30,
    tools: Annotated[
        str,
        typer.Option(
            help="'family' (the allow-list), 'full' (every tool: A1) or 'record' (F2: A5)."
        ),
    ] = "family",
    skill_delivery: Annotated[
        str, typer.Option(help="'prompt' (system prompt) or 'tool' (read_skill: ablation A3).")
    ] = "prompt",
    allow_paid: Annotated[
        bool, typer.Option("--allow-paid", help="Required for Anthropic models (spends money).")
    ] = False,
    read_only: Annotated[
        bool, typer.Option("--read-only", help="Ad-hoc switchboard run with no write tiers.")
    ] = False,
    no_judge: Annotated[
        bool,
        typer.Option(
            "--no-judge", help="Skip the LLM judge (free; e.g. collecting notes for calibration)."
        ),
    ] = False,
    run_cap: Annotated[
        float, typer.Option(help="Per-run spend cap in USD (never above the SPEC default).")
    ] = PER_RUN_CAP_USD,
) -> None:
    """Run graded tasks (--tasks) or one ad-hoc prompt (--prompt) through the agent loop."""
    if (prompt is None) == (tasks is None):
        raise typer.BadParameter("give exactly one of --prompt or --tasks")
    if model in PRICES and not allow_paid:
        raise typer.BadParameter(f"{model} costs money; pass --allow-paid after the owner's OK")
    if not 0 < run_cap <= PER_RUN_CAP_USD:
        raise typer.BadParameter(f"--run-cap must be in (0, {PER_RUN_CAP_USD}]")
    if tasks is not None:
        from understudy.cli_ops import run_tasks

        run_tasks(
            selection=tasks,
            model=model,
            condition=condition,
            skill_path=skill,
            skill_version=skill_version,
            repeats=repeats,
            num_ctx=num_ctx,
            think=think,
            run_cap=run_cap,
            use_judge=not no_judge,
            max_turns=max_turns,
            tools=tools,
            skill_delivery=skill_delivery,
        )
        return
    if prompt is None:  # unreachable: checked above; keeps the type checker exact
        raise typer.BadParameter("--prompt is required")
    try:
        env = _env()
        spec, allow, tiers = _server(server, family, env, read_only=read_only)
    except SettingsError as exc:
        raise typer.BadParameter(str(exc)) from exc

    adapter = make_adapter(model, env, num_ctx, think)
    run_id = f"{time.strftime('%Y%m%d-%H%M%S')}-{model.replace(':', '_')}-{secrets.token_hex(2)}"
    redactor = Redactor([env[v] for v in SECRET_VARS if env.get(v)])
    trace = TraceWriter(RUNS, run_id, redactor)
    system = build_system()
    limits = Limits()

    async def go() -> tuple[Outcome, list[str]]:
        async with open_session(spec, allow, only_registered=read_only) as session:
            outcome = await run_episode(
                run_id=run_id,
                adapter=adapter,
                session=session,
                system=system,
                prompt=prompt,
                trace=trace,
                limits=limits,
                ledger=Ledger(LEDGER, per_run_cap=run_cap),
            )
            return outcome, session.names

    started = time.time()
    try:
        outcome, names = anyio.run(go)
    except BudgetError as exc:
        typer.echo(f"refused: {exc}", err=True)
        raise typer.Exit(2) from exc

    meta = RunMeta(
        run_id=run_id,
        task_id="adhoc",
        split="none",
        family=family or "none",
        model=model,
        role="smoke",
        condition="C0",
        system_prompt_sha256=sha256(system),
        tool_subset=names,
        tool_subset_sha256=sha256("\n".join(names)),
        tool_server=spec.label,
        tool_server_version=spec.version,
        harness_commit=git_state(REPO),
        settings={**adapter.settings, "template": TEMPLATE_VERSION, "tiers": list(tiers)},
        limits=limits.__dict__,
        started_at=started,
        ended_at=time.time(),
        status=outcome.status,
        status_detail=outcome.detail,
        totals={
            "turns": outcome.turns,
            "usage": outcome.usage,
            "usd": round(outcome.usd, 6),
            "wall_s": outcome.wall_s,
            "tool_stats": outcome.tool_stats,
            "context_overflow": outcome.context_overflow,
        },
    )
    trace.write_meta(meta)
    summary: dict[str, Any] = {
        "run_id": run_id,
        "status": outcome.status,
        "detail": outcome.detail,
        "turns": outcome.turns,
        "tool_calls": outcome.tool_stats.get("calls", 0),
        "usd": round(outcome.usd, 4),
        "wall_s": outcome.wall_s,
        "final": redactor.text(outcome.final_text)[:600],
    }
    typer.echo(json.dumps(summary, indent=2, ensure_ascii=False))
    warn = Ledger(LEDGER).warning()
    if warn:
        typer.echo(warn, err=True)


def _server(
    server: str, family: str | None, env: dict[str, str], *, read_only: bool = False
) -> tuple[ServerSpec, list[str] | None, tuple[str, ...]]:
    if server == "mock":
        return mock_server(), None, ()
    if server != "switchboard":
        raise SettingsError("server must be 'mock' or 'switchboard'")
    if family is None or family not in FAMILIES:
        raise SettingsError(f"switchboard runs need --family, one of: {', '.join(FAMILIES)}")
    require(env, "SN_INSTANCE_URL", "SN_ALLOWED_HOST", "SN_USERNAME", "SN_PASSWORD")
    require(env, "SWITCHBOARD_BIN")
    check_pdi_url(env["SN_INSTANCE_URL"], env["SN_ALLOWED_HOST"])
    fam = FAMILIES[family]
    sb_dir = Path(env["SWITCHBOARD_BIN"]).resolve().parents[1]
    tiers: tuple[str, ...] = () if read_only else fam.tiers
    spec = switchboard_server(env, tiers, version=git_commit(sb_dir))
    return spec, list(fam.tools), tiers


@app.command()
def budget() -> None:
    """Show Anthropic spend against the caps (SPEC 8.1)."""
    ledger = Ledger(LEDGER)
    spent = ledger.spent()
    typer.echo(
        f"spent ${spent:.4f} of ${TOTAL_CAP_USD:.2f} "
        f"(remaining ${TOTAL_CAP_USD - spent:.4f}; per-run cap ${PER_RUN_CAP_USD:.2f})"
    )


from understudy import cli_ops  # noqa: E402 - registers the remaining commands on `app`

cli_ops.register(app)


def main() -> None:
    """Console-script entry point."""
    app()
