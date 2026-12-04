from typing import Any

import anyio
from mcp import Client

from mock_mcp import server as mock
from understudy.tools.convert import to_anthropic, to_ollama


def _run(coro_fn: Any) -> Any:
    mock.reset()
    return anyio.run(coro_fn)


def test_mock_lists_six_tools_that_convert_for_both_providers() -> None:
    async def go() -> Any:
        async with Client(mock.server) as client:
            return (await client.list_tools()).tools

    tools = _run(go)
    assert {t.name for t in tools} == {
        "table_query",
        "table_get",
        "table_create",
        "table_update",
        "incident_get",
        "group_search",
    }
    for tool in tools:
        o = to_ollama(tool)
        a = to_anthropic(tool)
        assert o["type"] == "function"
        assert o["function"]["name"] == a["name"] == tool.name
        assert o["function"]["parameters"] == a["input_schema"]
        assert a["input_schema"]["type"] == "object"


def test_incident_get_returns_the_record() -> None:
    async def go() -> Any:
        async with Client(mock.server) as client:
            return await client.call_tool("incident_get", {"number": "INC0000042"})

    result = _run(go)
    assert not result.is_error
    assert result.structured_content is not None
    assert result.structured_content["short_description"].startswith("Email client")


def test_unknown_record_is_a_tool_error_not_an_exception() -> None:
    async def go() -> Any:
        async with Client(mock.server) as client:
            return await client.call_tool("incident_get", {"number": "INC9999999"})

    result = _run(go)
    assert result.is_error


def test_create_then_query_round_trip() -> None:
    async def go() -> Any:
        async with Client(mock.server) as client:
            created = await client.call_tool(
                "table_create", {"table": "incident", "fields": {"number": "INC0000044"}}
            )
            found = await client.call_tool(
                "table_query", {"table": "incident", "equals": {"number": "INC0000044"}}
            )
            return created, found

    created, found = _run(go)
    assert not created.is_error
    assert found.structured_content["count"] == 1
