"""System prompt template and skill injection (SPEC §3.4).

One template for every model and condition. Its version and hash go into every trace.
The skill text (conditions C1/C2/C3) is appended under a `## Skill:` heading.
"""

from __future__ import annotations

import hashlib

TEMPLATE_VERSION = "system-v1"

_BASE = """\
You are a ServiceNow administrator working on a personal developer instance through tools.

- Use the tools to look things up and to make changes. Never guess record values, \
sys_ids or field names; read them first.
- If a tool returns an error, read it and correct your next call.
- If the task can't be done with the tools you have, say so plainly instead of pretending.
- When the task is finished, reply with a one-paragraph summary of what you did and \
what the final state is. Don't call any more tools after that."""


def build_system(skill_text: str | None = None, family: str | None = None) -> str:
    if not skill_text:
        return _BASE
    heading = f"## Skill: {family}" if family else "## Skill"
    return f"{_BASE}\n\n{heading}\n\n{skill_text.strip()}"


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
