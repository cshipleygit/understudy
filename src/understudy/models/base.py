"""The ModelAdapter protocol and the normalised Turn type (SPEC §3.2).

An adapter owns its provider's message history. The loop only ever does:
`begin()` once, then `next_turn()` and `add_tool_results()` until the model stops.
That keeps the loop identical for every model (SPEC §3.1).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol, cast

from mcp.types import Tool


@dataclass(frozen=True)
class ToolCall:
    """One tool call requested by the model."""

    id: str
    name: str
    arguments: dict[str, Any]
    valid_json: bool = True  # False when the provider sent arguments that aren't an object


def as_arguments(value: object) -> dict[str, Any] | None:
    """Tool-call arguments as a plain dict, or None if the provider sent something else.

    Typed `object` on purpose: SDK types promise a mapping, but a model can still emit
    junk, and the loop must count that as an invalid call rather than crash.
    """
    if isinstance(value, Mapping):
        return {str(k): v for k, v in cast(Mapping[Any, Any], value).items()}
    return None


@dataclass(frozen=True)
class ToolResult:
    """The outcome of one tool call, sent back to the model."""

    call_id: str
    name: str
    content: str
    is_error: bool


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0  # uncached input
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    output_tokens: int = 0

    @property
    def prompt_tokens(self) -> int:
        return self.input_tokens + self.cache_read_tokens + self.cache_write_tokens


@dataclass(frozen=True)
class Turn:
    """One assistant turn, normalised across providers."""

    text: str
    thinking: str
    tool_calls: list[ToolCall]
    usage: Usage
    stop_reason: str
    latency_s: float
    model_reported: str = ""  # what the provider says actually answered
    extra: dict[str, Any] = field(default_factory=dict[str, Any])


class ModelError(RuntimeError):
    """The model call failed (load failure, API error). The run becomes `model_error`
    or, for infrastructure failures such as an Ollama load crash, `harness_error`."""

    def __init__(self, message: str, *, harness: bool = False) -> None:
        super().__init__(message)
        self.harness = harness


class ModelAdapter(Protocol):
    """What the loop needs from a model provider."""

    @property
    def model(self) -> str: ...

    @property
    def settings(self) -> dict[str, Any]:
        """Every setting that affects output, for the trace (SPEC §6)."""
        ...

    def begin(self, system: str, tools: list[Tool], user: str) -> None:
        """Start a new conversation."""
        ...

    async def next_turn(self) -> Turn:
        """Call the model with the history so far and append its reply to the history."""
        ...

    def add_tool_results(self, results: list[ToolResult]) -> None:
        """Append the results of the previous turn's tool calls (all in one message)."""
        ...
