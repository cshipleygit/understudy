"""Anthropic spend ledger with the hard budget cap (SPEC §8.1).

Every Anthropic call is priced from its `usage` and appended to a JSONL ledger. Before a
run starts, the worst case (the per-run cap) must fit under the total cap; during a run,
each call is checked against both caps. Prices come from the one table below.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path

from understudy.models.base import Usage


@dataclass(frozen=True)
class Price:
    """USD per million tokens."""

    input: float
    output: float
    cache_read: float
    cache_write_5m: float


# Source: claude-api skill pricing table (cached 2026-11-03), checked 2026-11-21 (SPEC §0).
# Cache writes with the default 5-minute TTL cost 1.25x input.
PRICES: dict[str, Price] = {
    "claude-opus-5-5": Price(input=4.00, output=20.00, cache_read=0.20, cache_write_5m=5.00),
    "claude-sonnet-5-5": Price(input=2.00, output=10.00, cache_read=0.10, cache_write_5m=2.50),
}

TOTAL_CAP_USD = 50.0
WARN_AT_USD = 35.0
PER_RUN_CAP_USD = 1.50


class BudgetError(RuntimeError):
    """Spending would cross a cap; nothing further may be sent."""


def cost_usd(model: str, usage: Usage) -> float:
    if model not in PRICES:
        raise BudgetError(f"no price for model '{model}'; add it to ledger.PRICES first")
    p = PRICES[model]
    return (
        usage.input_tokens * p.input
        + usage.output_tokens * p.output
        + usage.cache_read_tokens * p.cache_read
        + usage.cache_write_tokens * p.cache_write_5m
    ) / 1_000_000


class Ledger:
    def __init__(
        self,
        path: Path,
        total_cap: float = TOTAL_CAP_USD,
        per_run_cap: float = PER_RUN_CAP_USD,
        warn_at: float = WARN_AT_USD,
    ) -> None:
        self.path = path
        self.total_cap = total_cap
        self.per_run_cap = per_run_cap
        self.warn_at = warn_at

    def spent(self) -> float:
        if not self.path.exists():
            return 0.0
        total = 0.0
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                total += float(json.loads(line)["usd"])
        return total

    def check_run_start(self) -> None:
        """Refuse to start a paid run whose worst case wouldn't fit under the total cap."""
        spent = self.spent()
        if spent + self.per_run_cap > self.total_cap:
            raise BudgetError(
                f"budget: ${spent:.2f} spent; a run may cost up to ${self.per_run_cap:.2f}, "
                f"which would pass the ${self.total_cap:.2f} cap"
            )

    def record(self, run_id: str, model: str, usage: Usage, run_spent_before: float) -> float:
        """Price one call, append it, and enforce the caps. Returns the call's cost."""
        usd = cost_usd(model, usage)
        entry = {
            "t": round(time.time(), 3),
            "run_id": run_id,
            "model": model,
            "input": usage.input_tokens,
            "cache_read": usage.cache_read_tokens,
            "cache_write": usage.cache_write_tokens,
            "output": usage.output_tokens,
            "usd": round(usd, 6),
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
        if run_spent_before + usd > self.per_run_cap:
            raise BudgetError(f"run {run_id} passed the ${self.per_run_cap:.2f} per-run cap")
        if self.spent() > self.total_cap:
            raise BudgetError(f"total spend passed the ${self.total_cap:.2f} cap")
        return usd

    def warning(self) -> str | None:
        spent = self.spent()
        if spent >= self.warn_at:
            return f"budget warning: ${spent:.2f} of ${self.total_cap:.2f} spent"
        return None
