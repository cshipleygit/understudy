"""Run variants: which settings make a run an ablation rather than a headline run (SPEC §9.4).

The headline runs use the 30-turn limit, 32K context, the model's default thinking, the family
tool subset and the skill in the system prompt. A run that differs in any of these is a
*variant*. The counted-cell check keys on the variant, so an ablation run is never skipped as
"already counted" by a headline run (or the reverse), and the headline report leaves variants
out. Records written before these settings existed read as the headline values.
"""

from __future__ import annotations

from typing import Any, NamedTuple

HEADLINE_TURNS = 30
HEADLINE_CTX = 32768


class Variant(NamedTuple):
    max_turns: int = HEADLINE_TURNS
    num_ctx: int | None = HEADLINE_CTX
    think: bool | None = None
    tool_set: str = "family"  # "family" (the allow-list) or "full" (every tool the server has)
    skill_delivery: str = "prompt"  # "prompt" (system prompt) or "tool" (read_skill tool)

    @property
    def label(self) -> str:
        parts: list[str] = []
        if self.max_turns != HEADLINE_TURNS:
            parts.append(f"turns{self.max_turns}")
        if self.num_ctx not in (HEADLINE_CTX, None):
            parts.append(f"ctx{(self.num_ctx or 0) // 1024}k")
        if self.think is not None:
            parts.append("think-on" if self.think else "think-off")
        if self.tool_set != "family":
            parts.append(f"{self.tool_set}-catalogue")
        if self.skill_delivery != "prompt":
            parts.append(f"skill-{self.skill_delivery}")
        return "+".join(parts) or "headline"


def variant_of(meta: dict[str, Any]) -> Variant:
    """The variant a run record belongs to. A paid model has no `num_ctx`: that reads as the
    headline value, so it is never counted as a context variant."""
    settings: dict[str, Any] = meta.get("settings") or {}
    limits: dict[str, Any] = meta.get("limits") or {}
    return Variant(
        max_turns=int(limits.get("max_turns", HEADLINE_TURNS)),
        num_ctx=settings.get("num_ctx") or HEADLINE_CTX,
        think=settings.get("think"),
        tool_set=str(settings.get("tool_set", "family")),
        skill_delivery=str(settings.get("skill_delivery", "prompt")),
    )
