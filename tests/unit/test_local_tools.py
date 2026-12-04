"""The read_skill tool (ablation A3) is answered locally and listed after the server's tools."""

import sys
from pathlib import Path

import anyio

from understudy.models.base import ToolCall
from understudy.tools.mcp_client import ServerSpec, open_session

REPO = Path(__file__).resolve().parents[2]


def test_read_skill_is_local_and_last() -> None:
    from mcp import StdioServerParameters

    spec = ServerSpec(
        label="mock",
        params=StdioServerParameters(
            command=sys.executable, args=["-m", "mock_mcp.server"], cwd=str(REPO)
        ),
        version=None,
    )

    async def go() -> tuple[list[str], str, int]:
        async with open_session(
            spec, ["group_search"], local_tools={"read_skill": ("Reads the skill.", "STEPS")}
        ) as s:
            result, detail = await s.call(ToolCall("1", "read_skill", {}))
            assert detail["local"] is True
            return s.names, result.content, s.stats.calls

    names, text, calls = anyio.run(go)
    assert names == ["group_search", "read_skill"]
    assert text == "STEPS"
    assert calls == 1


def test_record_level_tool_set_swaps_the_workflow_tool() -> None:
    import pytest

    from understudy.tools.subset import FAMILIES, record_level

    names = record_level("F2-catalog")
    assert "catalog_item_build" not in names
    assert {"table_create", "table_update"} <= set(names)
    assert set(FAMILIES["F2-catalog"].tools) - {"catalog_item_build"} <= set(names)
    with pytest.raises(ValueError):
        record_level("F1-incident")
