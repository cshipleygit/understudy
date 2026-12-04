"""The mock server over real stdio, the same way the harness will launch switchboard."""

import sys
from pathlib import Path
from typing import Any

import anyio
from mcp import Client, StdioServerParameters

REPO = Path(__file__).resolve().parents[2]


def test_mock_over_stdio_lists_and_calls_tools() -> None:
    params = StdioServerParameters(
        command=sys.executable, args=["-m", "mock_mcp.server"], cwd=str(REPO)
    )

    async def go() -> Any:
        async with Client(params) as client:
            names = {t.name for t in (await client.list_tools()).tools}
            result = await client.call_tool("group_search", {"name_contains": "net"})
            return names, result

    names, result = anyio.run(go)
    assert "incident_get" in names
    assert not result.is_error
    assert result.structured_content["groups"][0]["name"] == "Network"
