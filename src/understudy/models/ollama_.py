"""Ollama chat adapter (students) (SPEC §3.2, §10).

M2 findings it relies on (PLAN.md platform facts): tool calls come back as
`message.tool_calls[].function.{name, arguments}` without ids, so ids are made here;
thinking is `message.thinking`; `num_ctx` must be sent on every call; a gemma4 reload
can crash the runner, which is an infrastructure failure (`harness_error`).
"""

from __future__ import annotations

import time
from typing import Any

import anyio
import ollama
from mcp.types import Tool

from understudy.models.base import ModelError, ToolCall, ToolResult, Turn, Usage, as_arguments
from understudy.tools.convert import to_ollama

OVERFLOW_FRACTION = 0.95  # SPEC §10.2
_INFRA_MARKERS = ("llama-server", "cuda", "failed to load", "out of memory", "terminated")


class OllamaAdapter:
    def __init__(
        self,
        model: str,
        *,
        num_ctx: int = 32768,
        think: bool | None = None,
        seed: int = 1,
        keep_alive: str = "60m",
        digest: str | None = None,
        client: ollama.Client | None = None,
    ) -> None:
        self._model = model
        self._num_ctx = num_ctx
        self._think = think
        self._seed = seed
        self._keep_alive = keep_alive
        self._digest = digest
        self._client = client or ollama.Client()
        self._messages: list[Any] = []
        self._tools: list[dict[str, Any]] = []
        self._turns = 0

    @property
    def model(self) -> str:
        return self._model

    @property
    def settings(self) -> dict[str, Any]:
        return {
            "provider": "ollama",
            "num_ctx": self._num_ctx,
            "think": self._think,
            "seed": self._seed,
            "keep_alive": self._keep_alive,
            "model_digest": self._digest,
        }

    def begin(self, system: str, tools: list[Tool], user: str) -> None:
        self._tools = [to_ollama(t) for t in tools]
        self._messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        self._turns = 0

    def _chat(self) -> ollama.ChatResponse:
        return self._client.chat(  # pyright: ignore[reportUnknownMemberType] - overloads
            model=self._model,
            messages=self._messages,
            tools=self._tools or None,
            options={"num_ctx": self._num_ctx, "seed": self._seed},
            think=self._think,
            keep_alive=self._keep_alive,
        )

    async def next_turn(self) -> Turn:
        self._turns += 1
        t0 = time.perf_counter()
        try:
            resp = await anyio.to_thread.run_sync(self._chat)
        except ollama.ResponseError as exc:
            text = str(exc)
            infra = any(m in text.lower() for m in _INFRA_MARKERS)
            raise ModelError(f"ollama: {text[:500]}", harness=infra) from exc
        except (ConnectionError, OSError) as exc:
            raise ModelError(f"ollama not reachable: {exc}", harness=True) from exc
        latency = time.perf_counter() - t0

        msg = resp.message
        calls: list[ToolCall] = []
        for i, c in enumerate(msg.tool_calls or []):
            args = as_arguments(c.function.arguments)
            calls.append(
                ToolCall(
                    id=f"call_{self._turns}_{i}",
                    name=c.function.name,
                    arguments=args or {},
                    valid_json=args is not None,
                )
            )
        self._messages.append(msg)

        prompt = resp.prompt_eval_count or 0
        return Turn(
            text=msg.content or "",
            thinking=msg.thinking or "",
            tool_calls=calls,
            usage=Usage(input_tokens=prompt, output_tokens=resp.eval_count or 0),
            stop_reason="tool_use" if calls else (resp.done_reason or "stop"),
            latency_s=latency,
            model_reported=resp.model or self._model,
            extra={
                "context_overflow": prompt >= OVERFLOW_FRACTION * self._num_ctx,
                "load_s": round((resp.load_duration or 0) / 1e9, 2),
                "eval_tokens_per_s": round(
                    (resp.eval_count or 0) / ((resp.eval_duration or 1) / 1e9), 1
                ),
            },
        )

    def add_tool_results(self, results: list[ToolResult]) -> None:
        for r in results:
            content = f"ERROR: {r.content}" if r.is_error else r.content
            self._messages.append({"role": "tool", "tool_name": r.name, "content": content})
