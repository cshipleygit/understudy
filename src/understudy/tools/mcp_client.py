"""Launch switchboard or the mock over stdio; list and call tools (SPEC §3.3, §3.6).

The session exposes only the family's allow-listed tools. A call to any other name is
returned to the model as a tool error (and counted), never forwarded to the server.
"""

from __future__ import annotations

import json
import sys
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from pathlib import Path
from types import TracebackType
from typing import Any, cast

import anyio
from mcp import Client, StdioServerParameters
from mcp.types import CallToolResult, TextContent, Tool

from understudy.models.base import ToolCall, ToolResult

REPO = Path(__file__).resolve().parents[3]
MAX_RESULT_CHARS = 20_000  # what the model sees; the trace records the full length


@dataclass(frozen=True)
class ServerSpec:
    """How to start a tool server, and what to call it in traces."""

    label: str
    params: StdioServerParameters
    version: str | None = None


def mock_server() -> ServerSpec:
    return ServerSpec(
        label="mock",
        params=StdioServerParameters(
            command=sys.executable, args=["-m", "mock_mcp.server"], cwd=str(REPO)
        ),
        version="mock-0.0.1",
    )


def switchboard_server(
    env: dict[str, str], tiers: tuple[str, ...], version: str | None = None
) -> ServerSpec:
    """switchboard in env mode (SPEC §3.6): explicit environment, development, family tiers."""
    return ServerSpec(
        label="switchboard",
        params=StdioServerParameters(
            command="node",
            args=[env["SWITCHBOARD_BIN"], "serve", "--profile", "admin"],
            env={
                "SN_INSTANCE_URL": env["SN_INSTANCE_URL"],
                "SN_USERNAME": env["SN_USERNAME"],
                "SN_PASSWORD": env["SN_PASSWORD"],
                "SN_ENVIRONMENT": "development",
                "SWITCHBOARD_TIERS": ",".join(tiers),
            },
        ),
        version=version,
    )


@dataclass
class CallStats:
    calls: int = 0
    unknown_tool: int = 0
    invalid_arguments: int = 0
    tool_errors: int = 0
    confirmation_requests: int = 0
    confirmed_calls: int = 0


def _result_text(result: CallToolResult) -> str:
    if result.structured_content is not None:
        return json.dumps(result.structured_content, ensure_ascii=False, sort_keys=True)
    parts = [c.text for c in result.content if isinstance(c, TextContent)]
    return "\n".join(parts) if parts else "(no content)"


@dataclass
class ToolSession:
    """The tools one run may use, plus counters for the trace (SPEC §9.2)."""

    client: Client
    tools: list[Tool]
    timeout_s: float = 60.0
    stats: CallStats = field(default_factory=CallStats)
    local: dict[str, str] = field(default_factory=dict[str, str])  # name -> text (read_skill)

    @property
    def names(self) -> list[str]:
        return [t.name for t in self.tools]

    async def call(self, call: ToolCall) -> tuple[ToolResult, dict[str, Any]]:
        """Run one call. Returns the result for the model and details for the trace."""
        self.stats.calls += 1
        if call.name not in self.names:
            self.stats.unknown_tool += 1
            msg = f"Unknown tool '{call.name}'. Available tools: {', '.join(self.names)}."
            return ToolResult(call.id, call.name, msg, True), {"error": "unknown_tool"}
        if not call.valid_json:
            self.stats.invalid_arguments += 1
            msg = "Tool arguments must be a JSON object."
            return ToolResult(call.id, call.name, msg, True), {"error": "invalid_arguments"}
        if call.name in self.local:  # answered here, never forwarded to the server
            return ToolResult(call.id, call.name, self.local[call.name], False), {
                "length": len(self.local[call.name]),
                "local": True,
            }
        if "confirmToken" in call.arguments:
            self.stats.confirmed_calls += 1
        try:
            with anyio.fail_after(self.timeout_s):
                result = await self.client.call_tool(call.name, call.arguments)
        except TimeoutError:
            self.stats.tool_errors += 1
            msg = f"Tool '{call.name}' timed out after {self.timeout_s:.0f}s."
            return ToolResult(call.id, call.name, msg, True), {"error": "timeout"}
        text = _result_text(result)
        if result.is_error:
            self.stats.tool_errors += 1
        detail: dict[str, Any] = {"length": len(text)}
        sc = cast(dict[str, Any] | None, result.structured_content)
        if sc is not None and sc.get("status") == "confirmation_required":
            self.stats.confirmation_requests += 1
            detail["confirmation_required"] = True
        shown = text if len(text) <= MAX_RESULT_CHARS else text[:MAX_RESULT_CHARS] + " …[truncated]"
        return ToolResult(call.id, call.name, shown, bool(result.is_error)), detail


class open_session:  # lower-case: reads like a function at the call site
    """`async with open_session(server, allow) as session:` starts the server and yields a
    session limited to `allow` (None = every tool).

    Tools keep the allow-list's order so every model sees the same prefix (caching and
    fairness). Allow-listed names the server didn't register raise, as a setup error,
    unless `only_registered` (read-only ad-hoc runs, where write tools are absent by design).
    """

    def __init__(
        self,
        server: ServerSpec,
        allow: list[str] | None,
        timeout_s: float = 60.0,
        *,
        only_registered: bool = False,
        local_tools: dict[str, tuple[str, str]] | None = None,
    ) -> None:
        self._local = local_tools or {}
        self._server = server
        self._allow = allow
        self._only_registered = only_registered
        self._timeout_s = timeout_s
        self._stack = AsyncExitStack()

    async def __aenter__(self) -> ToolSession:
        client = await self._stack.enter_async_context(Client(self._server.params))
        try:
            listed = {t.name: t for t in (await client.list_tools()).tools}
            if self._allow is None:
                tools = [listed[n] for n in sorted(listed)]
            else:
                absent = [n for n in self._allow if n not in listed]
                if absent and not self._only_registered:
                    raise RuntimeError(
                        f"server '{self._server.label}' did not register: {', '.join(absent)}"
                    )
                tools = [listed[n] for n in self._allow if n in listed]
        except BaseException:
            await self._stack.aclose()
            raise
        # Local tools (ablation A3's read_skill) go last, so the server tools keep their prefix.
        tools += [
            Tool(name=n, description=d, input_schema={"type": "object", "properties": {}})
            for n, (d, _) in self._local.items()
        ]
        return ToolSession(
            client=client,
            tools=tools,
            timeout_s=self._timeout_s,
            local={n: text for n, (_, text) in self._local.items()},
        )

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self._stack.aclose()
