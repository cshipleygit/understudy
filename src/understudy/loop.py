"""The agent loop, identical for every model (SPEC §3.1).

begin -> [model turn -> run its tool calls -> send the results] ... until the model
answers without tool calls or a limit hits. Every turn, call and result is traced.
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from typing import Any

from understudy.ledger import PRICES, BudgetError, Ledger, cost_usd
from understudy.models.base import ModelAdapter, ModelError, ToolResult, Usage
from understudy.tools.mcp_client import ToolSession
from understudy.trace import RunStatus, TraceWriter


@dataclass(frozen=True)
class Limits:
    """The same for every model (SPEC §3.1)."""

    max_turns: int = 30
    max_tool_calls: int = 60
    wall_s: float = 900.0
    tool_timeout_s: float = 60.0


@dataclass
class Outcome:
    status: RunStatus
    detail: str | None = None
    final_text: str = ""
    turns: int = 0
    usage: dict[str, int] = field(default_factory=dict[str, int])
    usd: float = 0.0
    context_overflow: bool = False
    wall_s: float = 0.0
    tool_stats: dict[str, int] = field(default_factory=dict[str, int])


def _add(total: dict[str, int], u: Usage) -> None:
    for k, v in asdict(u).items():
        total[k] = total.get(k, 0) + int(v)


async def run_episode(
    *,
    run_id: str,
    adapter: ModelAdapter,
    session: ToolSession,
    system: str,
    prompt: str,
    trace: TraceWriter,
    limits: Limits | None = None,
    ledger: Ledger | None = None,
) -> Outcome:
    limits = limits or Limits()
    paid = adapter.model in PRICES
    if paid:
        if ledger is None:
            raise BudgetError("a paid model needs a ledger: every Anthropic call is recorded")
        ledger.check_run_start()

    session.timeout_s = limits.tool_timeout_s
    adapter.begin(system, session.tools, prompt)
    trace.event("start", model=adapter.model, tools=session.names, prompt=prompt)

    out = Outcome(status="completed")
    t0 = time.monotonic()

    def finish(status: RunStatus, detail: str | None = None) -> Outcome:
        out.status, out.detail = status, detail
        out.wall_s = round(time.monotonic() - t0, 2)
        out.tool_stats = asdict(session.stats)
        trace.event(
            "final",
            status=status,
            detail=detail,
            text=out.final_text,
            turns=out.turns,
            usage=out.usage,
            usd=round(out.usd, 6),
            wall_s=out.wall_s,
            tool_stats=out.tool_stats,
            context_overflow=out.context_overflow,
        )
        return out

    while True:
        if out.turns >= limits.max_turns:
            return finish("limit_exceeded", f"max_turns={limits.max_turns}")
        if time.monotonic() - t0 > limits.wall_s:
            return finish("limit_exceeded", f"wall_s={limits.wall_s:.0f}")

        try:
            turn = await adapter.next_turn()
        except ModelError as exc:
            trace.event("model_error", message=str(exc), harness=exc.harness)
            return finish("harness_error" if exc.harness else "model_error", str(exc))
        out.turns += 1
        _add(out.usage, turn.usage)

        usd = 0.0
        if paid and ledger is not None:
            try:
                usd = ledger.record(run_id, adapter.model, turn.usage, out.usd)
            except BudgetError as exc:
                out.usd += cost_usd(adapter.model, turn.usage)  # recorded before the stop
                trace.event("budget_stop", message=str(exc))
                return finish("limit_exceeded", f"budget: {exc}")
        out.usd += usd

        overflow = bool(turn.extra.get("context_overflow"))
        out.context_overflow = out.context_overflow or overflow
        trace.event(
            "turn",
            n=out.turns,
            text=turn.text,
            thinking=turn.thinking,
            tool_calls=[asdict(c) for c in turn.tool_calls],
            usage=asdict(turn.usage),
            usd=round(usd, 6),
            stop_reason=turn.stop_reason,
            latency_s=round(turn.latency_s, 2),
            model_reported=turn.model_reported,
            extra=turn.extra,
        )

        if not turn.tool_calls:
            out.final_text = turn.text
            detail: str | None = None
            if turn.stop_reason == "refusal":
                detail = "refusal"
            elif not turn.text.strip():
                detail = "empty_final_answer"
            return finish("completed", detail)

        if session.stats.calls + len(turn.tool_calls) > limits.max_tool_calls:
            return finish("limit_exceeded", f"max_tool_calls={limits.max_tool_calls}")

        results: list[ToolResult] = []
        for call in turn.tool_calls:
            trace.event("tool_call", id=call.id, name=call.name, arguments=call.arguments)
            result, detail_info = await session.call(call)
            results.append(result)
            preview: dict[str, Any] = {
                "id": call.id,
                "name": call.name,
                "is_error": result.is_error,
                "content": result.content[:4000],
                **detail_info,
            }
            trace.event("tool_result", **preview)
        adapter.add_tool_results(results)
