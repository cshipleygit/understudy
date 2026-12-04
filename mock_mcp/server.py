"""A tiny fake ServiceNow MCP server for offline tests (SPEC §3.5).

It is a test double, not a second implementation of switchboard: the data is a small
in-memory dict, the tools are few, and the descriptions are written for this mock.
Run it over stdio with `python -m mock_mcp.server`.
"""

from __future__ import annotations

import copy
import itertools
from typing import Any

from mcp.server import MCPServer

_SEED: dict[str, list[dict[str, Any]]] = {
    "incident": [
        {
            "sys_id": "a1",
            "number": "INC0000042",
            "short_description": "Email client crashes when opening attachments",
            "priority": "3",
            "state": "1",
            "assignment_group": "",
        },
        {
            "sys_id": "a2",
            "number": "INC0000043",
            "short_description": "VPN drops every 10 minutes for the sales team",
            "priority": "2",
            "state": "1",
            "assignment_group": "g2",
        },
    ],
    "sys_user_group": [
        {"sys_id": "g1", "name": "Service Desk"},
        {"sys_id": "g2", "name": "Network"},
        {"sys_id": "g3", "name": "Email Support"},
    ],
}

_TABLES: dict[str, list[dict[str, Any]]] = copy.deepcopy(_SEED)
_ids = itertools.count(1)

server = MCPServer(name="mock-servicenow", version="0.0.1")


def reset() -> None:
    """Restore the seed data (tests call this between cases)."""
    _TABLES.clear()
    _TABLES.update(copy.deepcopy(_SEED))


def _table(name: str) -> list[dict[str, Any]]:
    if name not in _TABLES:
        raise ValueError(f"unknown table '{name}'; known tables: {sorted(_TABLES)}")
    return _TABLES[name]


def _matches(row: dict[str, Any], equals: dict[str, str]) -> bool:
    return all(str(row.get(k, "")) == v for k, v in equals.items())


@server.tool()
def table_query(
    table: str, equals: dict[str, str] | None = None, limit: int = 10
) -> dict[str, Any]:
    """Find records in a table. `equals` maps field names to exact values (all must match)."""
    rows = [r for r in _table(table) if _matches(r, equals or {})]
    return {"count": len(rows), "records": rows[: max(1, min(limit, 50))]}


@server.tool()
def table_get(table: str, sys_id: str) -> dict[str, Any]:
    """Read one record by its sys_id."""
    for row in _table(table):
        if row["sys_id"] == sys_id:
            return row
    raise ValueError(f"no record with sys_id '{sys_id}' in '{table}'")


@server.tool()
def table_create(table: str, fields: dict[str, str]) -> dict[str, Any]:
    """Create a record and return it, including its new sys_id."""
    row: dict[str, Any] = {"sys_id": f"new{next(_ids)}", **fields}
    _table(table).append(row)
    return row


@server.tool()
def table_update(table: str, sys_id: str, fields: dict[str, str]) -> dict[str, Any]:
    """Change fields on an existing record and return the updated record."""
    row = table_get(table, sys_id)
    row.update(fields)
    return row


@server.tool()
def incident_get(number: str) -> dict[str, Any]:
    """Read one incident by its number, for example INC0000042."""
    for row in _table("incident"):
        if row["number"] == number:
            return row
    raise ValueError(f"no incident with number '{number}'")


@server.tool()
def group_search(name_contains: str) -> dict[str, Any]:
    """Find assignment groups whose name contains the given text (case-insensitive)."""
    needle = name_contains.lower()
    rows = [g for g in _table("sys_user_group") if needle in g["name"].lower()]
    return {"count": len(rows), "groups": rows}


if __name__ == "__main__":
    server.run()
