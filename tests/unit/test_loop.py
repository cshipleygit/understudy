"""The agent loop with a scripted model against the in-process mock server."""

import json
from pathlib import Path
from typing import Any

import anyio
from mcp import Client
from mcp.types import Tool

from mock_mcp import server as mock
from understudy.ledger import Ledger
from understudy.loop import Limits, Outcome, run_episode
from understudy.models.base import ModelError, ToolCall, ToolResult, Turn, Usage
from understudy.tools.mcp_client import ToolSession
from understudy.trace import Redactor, TraceWriter


class ScriptedAdapter:
    """Plays back a list of turns; records what the loop sent it."""

    def __init__(self, turns: list[Turn | Exception], model: str = "scripted") -> None:
        self._turns = list(turns)
        self._model = model
        self.results: list[list[ToolResult]] = []
        self.begun_with: tuple[str, list[str], str] | None = None

    @property
    def model(self) -> str:
        return self._model

    @property
    def settings(self) -> dict[str, Any]:
        return {"provider": "scripted"}

    def begin(self, system: str, tools: list[Tool], user: str) -> None:
        self.begun_with = (system, [t.name for t in tools], user)

    async def next_turn(self) -> Turn:
        nxt = self._turns.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return nxt

    def add_tool_results(self, results: list[ToolResult]) -> None:
        self.results.append(results)


def turn(text: str = "", calls: list[ToolCall] | None = None, usage: Usage | None = None) -> Turn:
    return Turn(
        text=text,
        thinking="",
        tool_calls=calls or [],
        usage=usage or Usage(input_tokens=100, output_tokens=10),
        stop_reason="tool_use" if calls else "end_turn",
        latency_s=0.01,
    )


def run(
    tmp_path: Path,
    adapter: ScriptedAdapter,
    limits: Limits | None = None,
    ledger: Ledger | None = None,
    allow: list[str] | None = None,
) -> tuple[Outcome, list[dict[str, Any]]]:
    mock.reset()
    trace = TraceWriter(tmp_path, "r1", Redactor(["hunter2secret"]))

    async def go() -> Outcome:
        async with Client(mock.server) as client:
            tools = (await client.list_tools()).tools
            if allow is not None:
                tools = [t for t in tools if t.name in allow]
            session = ToolSession(client=client, tools=tools)
            return await run_episode(
                run_id="r1",
                adapter=adapter,
                session=session,
                system="sys",
                prompt="hunter2secret what is INC0000042?",
                trace=trace,
                limits=limits,
                ledger=ledger,
            )

    outcome = anyio.run(go)
    events = [json.loads(line) for line in trace.events_path.read_text().splitlines()]
    return outcome, events


def test_tool_call_then_answer_completes_and_is_traced(tmp_path: Path) -> None:
    adapter = ScriptedAdapter(
        [
            turn(calls=[ToolCall("c1", "incident_get", {"number": "INC0000042"})]),
            turn(text="It is about email."),
        ]
    )
    outcome, events = run(tmp_path, adapter)
    assert outcome.status == "completed"
    assert outcome.detail is None
    assert outcome.final_text == "It is about email."
    assert outcome.turns == 2
    assert outcome.tool_stats["calls"] == 1
    assert outcome.usage == {
        "input_tokens": 200,
        "cache_read_tokens": 0,
        "cache_write_tokens": 0,
        "output_tokens": 20,
    }
    sent = adapter.results[0][0]
    assert sent.call_id == "c1" and not sent.is_error and "Email client" in sent.content
    kinds = [e["kind"] for e in events]
    assert kinds == ["start", "turn", "tool_call", "tool_result", "turn", "final"]
    # The secret in the prompt never reaches the trace file.
    assert "hunter2secret" not in (tmp_path / "r1.jsonl").read_text()


def test_unknown_and_disallowed_tools_are_errors_for_the_model(tmp_path: Path) -> None:
    adapter = ScriptedAdapter(
        [
            turn(
                calls=[
                    ToolCall("c1", "delete_everything", {}),
                    ToolCall("c2", "table_create", {"table": "incident", "fields": {}}),
                    ToolCall("c3", "incident_get", {}, valid_json=False),
                ]
            ),
            turn(text="done"),
        ]
    )
    outcome, _ = run(tmp_path, adapter, allow=["incident_get"])
    results = adapter.results[0]
    assert [r.is_error for r in results] == [True, True, True]
    assert "Available tools: incident_get" in results[0].content
    assert outcome.tool_stats["unknown_tool"] == 2  # not in the subset counts as unknown
    assert outcome.tool_stats["invalid_arguments"] == 1


def test_tool_error_from_server_is_returned_not_raised(tmp_path: Path) -> None:
    adapter = ScriptedAdapter(
        [turn(calls=[ToolCall("c1", "incident_get", {"number": "INC404"})]), turn(text="ok")]
    )
    outcome, _ = run(tmp_path, adapter)
    assert adapter.results[0][0].is_error
    assert outcome.tool_stats["tool_errors"] == 1
    assert outcome.status == "completed"


def test_max_turns_limit(tmp_path: Path) -> None:
    loop_call = ToolCall("c", "group_search", {"name_contains": "net"})
    adapter = ScriptedAdapter([turn(calls=[loop_call]) for _ in range(5)])
    outcome, _ = run(tmp_path, adapter, limits=Limits(max_turns=3))
    assert outcome.status == "limit_exceeded"
    assert outcome.detail == "max_turns=3"
    assert outcome.turns == 3


def test_max_tool_calls_limit(tmp_path: Path) -> None:
    calls = [ToolCall(f"c{i}", "group_search", {"name_contains": "x"}) for i in range(3)]
    adapter = ScriptedAdapter([turn(calls=calls), turn(calls=calls)])
    outcome, _ = run(tmp_path, adapter, limits=Limits(max_tool_calls=4))
    assert outcome.status == "limit_exceeded"
    assert outcome.detail == "max_tool_calls=4"


def test_model_errors_map_to_model_or_harness_error(tmp_path: Path) -> None:
    out1, _ = run(tmp_path, ScriptedAdapter([ModelError("bad request")]))
    assert out1.status == "model_error"
    out2, _ = run(tmp_path / "b", ScriptedAdapter([ModelError("CUDA crash", harness=True)]))
    assert out2.status == "harness_error"


def test_empty_final_answer_is_flagged(tmp_path: Path) -> None:
    outcome, _ = run(tmp_path, ScriptedAdapter([turn(text="  ")]))
    assert outcome.status == "completed"
    assert outcome.detail == "empty_final_answer"


def test_paid_model_is_priced_and_stopped_at_the_per_run_cap(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "ledger.jsonl", total_cap=50.0, per_run_cap=0.05)
    big = Usage(input_tokens=5000, output_tokens=1000)  # $0.02 + $0.02 = $0.04 on Opus 5.5
    adapter = ScriptedAdapter(
        [
            turn(calls=[ToolCall("c1", "group_search", {"name_contains": "net"})], usage=big),
            turn(text="never reached", usage=big),
        ],
        model="claude-opus-5-5",
    )
    outcome, events = run(tmp_path, adapter, ledger=ledger)
    assert outcome.status == "limit_exceeded"
    assert outcome.detail is not None and outcome.detail.startswith("budget:")
    assert abs(outcome.usd - 0.08) < 1e-9
    assert abs(ledger.spent() - 0.08) < 1e-9  # both calls are in the ledger
    assert events[-1]["kind"] == "final"
