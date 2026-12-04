"""Run-time placeholders and fixtures (SPEC §4.6).

Placeholders: `{fixtures.<name>.<field>}` (a value from a fixture created for this run)
and `{run.tag}` (a short unique tag for the run). An unknown placeholder is an error,
never left in place, so a task can't silently check the wrong thing.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from understudy.pdi.client import PdiClient
from understudy.tasks.schema import Task

_PLACEHOLDER = re.compile(r"\{(fixtures\.[a-z][a-z0-9_]*\.[a-z_][a-z0-9_.]*|run\.tag)\}")


class TemplateError(ValueError):
    pass


@dataclass
class RunContext:
    tag: str
    fixtures: dict[str, dict[str, Any]] = field(default_factory=dict[str, dict[str, Any]])

    def fill(self, text: str) -> str:
        def sub(m: re.Match[str]) -> str:
            key = m.group(1)
            if key == "run.tag":
                return self.tag
            _, name, fld = key.split(".", 2)
            if name not in self.fixtures or fld not in self.fixtures[name]:
                raise TemplateError(f"unknown placeholder {{{key}}}")
            return str(self.fixtures[name][fld])

        out = _PLACEHOLDER.sub(sub, text)
        if "{fixtures." in out or "{run." in out:
            raise TemplateError(f"malformed placeholder in {text!r}")
        return out

    def fill_any(self, value: Any) -> Any:
        if isinstance(value, str):
            return self.fill(value)
        if isinstance(value, dict):
            return {k: self.fill_any(v) for k, v in value.items()}  # pyright: ignore[reportUnknownVariableType]
        if isinstance(value, list):
            return [self.fill_any(v) for v in value]  # pyright: ignore[reportUnknownVariableType]
        return value


def create_fixtures(client: PdiClient, task: Task, ctx: RunContext) -> None:
    """Create (or look up) the task's fixtures in order; later ones may refer to earlier ones."""
    for fx in task.fixtures:
        if fx.lookup is not None:
            rows = client.query(fx.table, ctx.fill(fx.lookup), limit=2)
            if len(rows) != 1:
                raise TemplateError(
                    f"lookup fixture {fx.name}: {len(rows)} matches, need exactly 1"
                )
            ctx.fixtures[fx.name] = rows[0]
        else:
            ctx.fixtures[fx.name] = client.create(fx.table, ctx.fill_any(fx.values))
