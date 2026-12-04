"""Diagnostic (M16): why gemma4:12b with the F2/F3 skill ends its first turn with no call.

Replays turn 1 of recorded runs on Ollama with the same model, system prompt (rebuilt from
the skill and checked against the run's `system_prompt_sha256`), task prompt, tools, num_ctx
and thinking setting, under prompt variants. switchboard is started only to list its tools:
no tool is called, nothing touches PDI records, and nothing here is a counted run.

Variants: `recorded`; `drop<i>` (the skill without its i-th section); `only<i>` (only that
section); `base_only` (no skill).

Usage (GPU and Ollama needed; free):
  uv run python scripts/probe_gemma_empty_turn.py <run_id>[,<run_id>...] [seeds] [variant prefixes]
  e.g. ... <ids> 3 recorded,drop2:
Results: results/gemma-empty-turn.md.
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
from pathlib import Path
from typing import Any

import ollama

from understudy.prompts import build_system, sha256
from understudy.settings import load_env
from understudy.tools.convert import to_ollama
from understudy.tools.mcp_client import open_session, switchboard_server
from understudy.tools.subset import FAMILIES

REPO = Path(__file__).resolve().parents[1]
RUNS = REPO / "runs"


async def _tools(meta: dict[str, Any]) -> list[dict[str, Any]]:
    env = load_env(REPO / ".env")
    allow = [n for n in meta["tool_subset"] if n != "read_skill"]
    async with open_session(switchboard_server(env, FAMILIES[meta["family"]].tiers), allow) as s:
        return [to_ollama(t) for t in s.tools]


def variants(system: str) -> dict[str, str]:
    base, sep, skill = system.partition("\n\n## Skill")
    head, _, body = skill.partition("\n\n")
    parts = re.split(r"(?m)^(?=#+ )", body)
    out = {"recorded": system, "base_only": base}
    for i, part in enumerate(parts):
        title = part.strip().splitlines()[0][:30] if part.strip() else "(empty)"
        rest = "".join(p for j, p in enumerate(parts) if j != i)
        out[f"drop{i}:{title}"] = base + sep + head + "\n\n" + rest
        out[f"only{i}:{title}"] = base + sep + head + "\n\n" + part
    return out


def main() -> int:
    run_ids = sys.argv[1].split(",")
    seeds = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    keep = sys.argv[3].split(",") if len(sys.argv) > 3 else None
    client = ollama.Client()
    tools: dict[str, list[dict[str, Any]]] = {}
    for rid in run_ids:
        meta = json.loads((RUNS / f"{rid}.meta.json").read_text(encoding="utf-8"))
        start = next(
            json.loads(line)
            for line in (RUNS / f"{rid}.jsonl").read_text(encoding="utf-8").splitlines()
            if '"kind": "start"' in line
        )
        family = str(meta["family"])
        if family not in tools:
            tools[family] = asyncio.run(_tools(meta))
        skill = None
        if meta["condition"] == "C1":
            skill = (REPO / "skills" / family / str(meta["skill_version"]) / "SKILL.md").read_text(
                encoding="utf-8"
            )
        system = build_system(skill, family)
        if sha256(system) != meta["system_prompt_sha256"]:
            print(f"{rid}: rebuilt system prompt differs from the run's; skipped")
            continue
        st = meta["settings"]
        print("==", rid)
        for name, prompt in variants(system).items():
            if keep and not any(name.startswith(k) for k in keep):
                continue
            for seed in range(1, seeds + 1):
                r = client.chat(  # pyright: ignore[reportUnknownMemberType]
                    model=meta["model"],
                    messages=[
                        {"role": "system", "content": prompt},
                        {"role": "user", "content": start["prompt"]},
                    ],
                    tools=tools[family],
                    options={"num_ctx": st["num_ctx"], "seed": seed},
                    think=st["think"],
                    keep_alive="10m",
                )
                calls = [c.function.name for c in (r.message.tool_calls or [])]
                print(
                    f"  {name:40} seed={seed} calls={calls} content={len(r.message.content or '')}"
                    f" thinking={len(r.message.thinking or '')} eval={r.eval_count}"
                )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
