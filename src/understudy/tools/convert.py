"""MCP tool schema to Anthropic tool and Ollama function schemas.

Both targets get the same name, description and JSON Schema, so every model sees
identical tool definitions (SPEC §3.1).
"""

from typing import Any

from mcp.types import Tool

_EMPTY_SCHEMA: dict[str, Any] = {"type": "object", "properties": {}}


def _schema(tool: Tool) -> dict[str, Any]:
    schema = dict(tool.input_schema) if tool.input_schema else dict(_EMPTY_SCHEMA)
    schema.setdefault("type", "object")
    schema.setdefault("properties", {})
    return schema


def to_ollama(tool: Tool) -> dict[str, Any]:
    """An Ollama `tools` entry (OpenAI-style function definition)."""
    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": tool.description or "",
            "parameters": _schema(tool),
        },
    }


def to_anthropic(tool: Tool) -> dict[str, Any]:
    """An Anthropic Messages API `tools` entry."""
    return {
        "name": tool.name,
        "description": tool.description or "",
        "input_schema": _schema(tool),
    }
