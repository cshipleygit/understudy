"""Both adapters against fake provider clients (no network, no spend)."""

from typing import Any

import anyio
import ollama
import pytest
from anthropic.types import Message
from mcp.types import Tool

from understudy.models.anthropic_ import AnthropicAdapter
from understudy.models.base import ModelError, ToolResult
from understudy.models.ollama_ import OllamaAdapter

TOOL = Tool(
    name="incident_get",
    description="Read an incident.",
    input_schema={"type": "object", "properties": {"number": {"type": "string"}}},
)


# ---------------------------------------------------------------- Ollama


class FakeOllama:
    def __init__(self, replies: list[dict[str, Any] | Exception]) -> None:
        self.replies = replies
        self.calls: list[dict[str, Any]] = []

    def chat(self, **kw: Any) -> ollama.ChatResponse:
        self.calls.append(kw)
        nxt = self.replies.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return ollama.ChatResponse.model_validate(nxt)


def ollama_reply(message: dict[str, Any], prompt: int = 100) -> dict[str, Any]:
    return {
        "model": "gemma4:12b",
        "done": True,
        "done_reason": "stop",
        "message": {"role": "assistant", **message},
        "prompt_eval_count": prompt,
        "eval_count": 20,
        "eval_duration": 1_000_000_000,
        "load_duration": 0,
    }


def test_ollama_makes_ids_sends_num_ctx_and_formats_results() -> None:
    fake = FakeOllama(
        [
            ollama_reply(
                {
                    "content": "",
                    "thinking": "look it up",
                    "tool_calls": [
                        {"function": {"name": "incident_get", "arguments": {"number": "1"}}}
                    ],
                }
            )
        ]
    )
    a = OllamaAdapter("gemma4:12b", num_ctx=32768, client=fake)  # type: ignore[arg-type]
    a.begin("sys", [TOOL], "hi")
    t = anyio.run(a.next_turn)
    assert t.tool_calls[0].id == "call_1_0"
    assert t.tool_calls[0].arguments == {"number": "1"}
    assert t.thinking == "look it up"
    assert t.stop_reason == "tool_use"
    assert t.extra["context_overflow"] is False
    assert fake.calls[0]["options"] == {"num_ctx": 32768, "seed": 1}
    assert fake.calls[0]["tools"][0]["function"]["name"] == "incident_get"
    a.add_tool_results([ToolResult("call_1_0", "incident_get", "nope", True)])
    assert fake.calls[0]["messages"][-1] == {
        "role": "tool",
        "tool_name": "incident_get",
        "content": "ERROR: nope",
    }


def test_ollama_flags_context_overflow() -> None:
    fake = FakeOllama([ollama_reply({"content": "x"}, prompt=32000)])
    a = OllamaAdapter("m", num_ctx=32768, client=fake)  # type: ignore[arg-type]
    a.begin("s", [], "u")
    assert anyio.run(a.next_turn).extra["context_overflow"] is True


@pytest.mark.parametrize(
    ("error", "harness"),
    [
        (ollama.ResponseError("llama-server process has terminated: CUDA error"), True),
        (ollama.ResponseError("invalid tool schema"), False),
        (ConnectionError("refused"), True),
    ],
)
def test_ollama_errors_are_classified(error: Exception, harness: bool) -> None:
    a = OllamaAdapter("m", client=FakeOllama([error]))  # type: ignore[arg-type]
    a.begin("s", [], "u")
    with pytest.raises(ModelError) as exc:
        anyio.run(a.next_turn)
    assert exc.value.harness is harness


# ---------------------------------------------------------------- Anthropic


class _Stream:
    def __init__(self, message: Message) -> None:
        self._message = message

    async def __aenter__(self) -> "_Stream":
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def get_final_message(self) -> Message:
        return self._message


class FakeAnthropic:
    def __init__(self, messages: list[Message]) -> None:
        self._messages = messages
        self.requests: list[dict[str, Any]] = []
        self.messages = self

    def stream(self, **kw: Any) -> _Stream:
        self.requests.append(kw)
        return _Stream(self._messages.pop(0))


def anthropic_message(content: list[dict[str, Any]], stop: str) -> Message:
    return Message.model_validate(
        {
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "model": "claude-opus-5-5",
            "content": content,
            "stop_reason": stop,
            "stop_sequence": None,
            "usage": {
                "input_tokens": 10,
                "output_tokens": 50,
                "cache_read_input_tokens": 900,
                "cache_creation_input_tokens": 100,
            },
        }
    )


def test_anthropic_request_shape_parsing_and_history() -> None:
    fake = FakeAnthropic(
        [
            anthropic_message(
                [
                    {"type": "thinking", "thinking": "need the incident", "signature": "sig"},
                    {"type": "text", "text": "Looking."},
                    {"type": "tool_use", "id": "tu_1", "name": "incident_get", "input": {"n": 1}},
                ],
                "tool_use",
            )
        ]
    )
    a = AnthropicAdapter(client=fake)  # type: ignore[arg-type]
    a.begin("sys", [TOOL], "hi")
    t = anyio.run(a.next_turn)

    req = fake.requests[0]
    assert req["model"] == "claude-opus-5-5"
    assert req["thinking"] == {"type": "adaptive", "display": "summarized"}
    assert req["output_config"] == {"effort": "high"}
    assert req["cache_control"] == {"type": "ephemeral"}
    assert "fallbacks" not in req and "tool_choice" not in req
    assert req["tools"][0]["name"] == "incident_get"

    assert t.thinking == "need the incident"
    assert t.text == "Looking."
    assert t.tool_calls[0].id == "tu_1" and t.tool_calls[0].arguments == {"n": 1}
    assert t.usage.cache_read_tokens == 900 and t.usage.cache_write_tokens == 100
    assert t.model_reported == "claude-opus-5-5"

    a.add_tool_results([ToolResult("tu_1", "incident_get", "{}", False)])
    history = req["messages"]  # the same list object the adapter appends to
    assert history[1]["role"] == "assistant"  # content blocks, thinking included
    assert history[2]["content"][0] == {
        "type": "tool_result",
        "tool_use_id": "tu_1",
        "content": "{}",
        "is_error": False,
    }
