"""Anthropic Messages API adapter (teacher and ceiling) (SPEC §3.2).

Manual loop (not the Tool Runner) so the loop stays identical to the Ollama path.
Streaming with `get_final_message()`, adaptive thinking with summaries (they go into
the trace for the distiller), effort set explicitly (Opus 5.5 defaults to `medium`),
`tool_choice` auto, top-level prompt caching. History is append-only: assistant
content blocks, thinking included, go back unchanged.

No server-side `fallbacks`: a fallback would silently change the teacher model, so a
refusal ends the run and is recorded (SPEC §3.2). No eager input streaming: tool
inputs are small, and keeping the API's input validation keeps traces faithful.
"""

from __future__ import annotations

import time
from typing import Any, cast

import anthropic
from anthropic.types import MessageParam, ToolParam
from mcp.types import Tool

from understudy.models.base import ModelError, ToolCall, ToolResult, Turn, Usage, as_arguments
from understudy.tools.convert import to_anthropic

TEACHER_MODEL = "claude-opus-5-5"


class AnthropicAdapter:
    def __init__(
        self,
        model: str = TEACHER_MODEL,
        *,
        effort: str = "high",
        max_tokens: int = 32000,
        client: anthropic.AsyncAnthropic | None = None,
    ) -> None:
        self._model = model
        self._effort = effort
        self._max_tokens = max_tokens
        self._client = client
        self._system = ""
        self._tools: list[ToolParam] = []
        self._messages: list[MessageParam] = []

    @property
    def model(self) -> str:
        return self._model

    @property
    def settings(self) -> dict[str, Any]:
        return {
            "provider": "anthropic",
            "effort": self._effort,
            "thinking": {"type": "adaptive", "display": "summarized"},
            "max_tokens": self._max_tokens,
            "tool_choice": "auto",
            "cache_control": "ephemeral (top-level)",
            "fallbacks": None,
        }

    def begin(self, system: str, tools: list[Tool], user: str) -> None:
        self._system = system
        self._tools = [cast(ToolParam, to_anthropic(t)) for t in tools]
        self._messages = [{"role": "user", "content": user}]

    async def next_turn(self) -> Turn:
        client = self._client or anthropic.AsyncAnthropic()
        self._client = client
        t0 = time.perf_counter()
        try:
            async with client.messages.stream(
                model=self._model,
                max_tokens=self._max_tokens,
                system=self._system,
                tools=self._tools,
                messages=self._messages,
                thinking={"type": "adaptive", "display": "summarized"},
                output_config={"effort": cast(Any, self._effort)},
                cache_control={"type": "ephemeral"},
            ) as stream:
                msg = await stream.get_final_message()
        except anthropic.AuthenticationError as exc:
            raise ModelError("anthropic: authentication failed (check ANTHROPIC_API_KEY)") from exc
        except anthropic.APIStatusError as exc:
            raise ModelError(f"anthropic: HTTP {exc.status_code}: {exc.message[:300]}") from exc
        except anthropic.APIConnectionError as exc:
            raise ModelError(f"anthropic: connection failed: {exc}", harness=True) from exc
        latency = time.perf_counter() - t0

        self._messages.append({"role": "assistant", "content": msg.content})

        texts: list[str] = []
        thinking: list[str] = []
        calls: list[ToolCall] = []
        for block in msg.content:
            if block.type == "text":
                texts.append(block.text)
            elif block.type == "thinking":
                thinking.append(block.thinking)
            elif block.type == "tool_use":
                args = as_arguments(block.input)
                calls.append(
                    ToolCall(
                        id=block.id,
                        name=block.name,
                        arguments=args or {},
                        valid_json=args is not None,
                    )
                )

        u = msg.usage
        extra: dict[str, Any] = {}
        if msg.stop_reason == "refusal" and msg.stop_details is not None:
            extra["stop_details"] = msg.stop_details.model_dump(mode="json")
        return Turn(
            text="\n".join(texts),
            thinking="\n".join(thinking),
            tool_calls=calls,
            usage=Usage(
                input_tokens=u.input_tokens,
                cache_read_tokens=u.cache_read_input_tokens or 0,
                cache_write_tokens=u.cache_creation_input_tokens or 0,
                output_tokens=u.output_tokens,
            ),
            stop_reason=msg.stop_reason or "unknown",
            latency_s=latency,
            model_reported=msg.model,
            extra=extra,
        )

    def add_tool_results(self, results: list[ToolResult]) -> None:
        self._messages.append(
            {
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": r.call_id,
                        "content": r.content,
                        "is_error": r.is_error,
                    }
                    for r in results
                ],
            }
        )
