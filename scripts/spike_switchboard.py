"""M2 spike: switchboard over stdio (SPEC §3.6).

1. Which tools switchboard registers for each family's tier set (and whether every
   allow-listed tool is there).
2. How many prompt tokens the tool definitions cost gemma4:12b: each family subset vs
   the full catalogue (feeds ablation A1).
3. gemma4:12b makes one real, read-only call (`instance_check`) against the PDI.

Reads `.env` (values never printed). Host-locked to SN_ALLOWED_HOST. Stops after any
authentication failure (one-401 rule). Writes runs/spike/m2-switchboard-<time>.json.
Usage: uv run python scripts/spike_switchboard.py
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import anyio
import ollama
from mcp import Client, StdioServerParameters

from understudy.settings import check_pdi_url, load_env, require
from understudy.tools.convert import to_ollama
from understudy.tools.subset import FAMILIES, missing, subset

REPO = Path(__file__).resolve().parents[1]
MODEL = "gemma4:12b"
NUM_CTX = 32768  # one load for everything: gemma4 reloads can crash (M2 finding)
TIER_SETS: dict[str, tuple[str, ...]] = {
    "read-only": (),
    **{key: fam.tiers for key, fam in FAMILIES.items()},
    "all-tiers": ("write", "elevated", "atf", "cmdb_write"),
}
SYSTEM = (
    "You are a ServiceNow administrator working on a developer instance. "
    "Use the tools to look things up; never guess. Reply in one or two sentences."
)


class AuthStop(RuntimeError):
    """switchboard reported an authentication failure: stop, don't retry."""


def params(env: dict[str, str], tiers: tuple[str, ...]) -> StdioServerParameters:
    return StdioServerParameters(
        command="node",
        args=[env["SWITCHBOARD_BIN"], "serve", "--profile", "admin"],
        env={
            "SN_INSTANCE_URL": env["SN_INSTANCE_URL"],
            "SN_USERNAME": env["SN_USERNAME"],
            "SN_PASSWORD": env["SN_PASSWORD"],
            "SN_ENVIRONMENT": "development",
            "SWITCHBOARD_TIERS": ",".join(tiers),
        },
    )


async def list_tools(env: dict[str, str], tiers: tuple[str, ...]) -> list[Any]:
    async with Client(params(env, tiers)) as mcp:
        return list((await mcp.list_tools()).tools)


def prompt_tokens(client: ollama.Client, tools: list[dict[str, Any]] | None) -> int:
    resp = client.chat(
        model=MODEL,
        messages=[{"role": "system", "content": SYSTEM}, {"role": "user", "content": "Say OK."}],
        tools=tools,
        options={"num_ctx": NUM_CTX, "num_predict": 1, "seed": 1},
        keep_alive="10m",
        think=False,
    )
    return resp.prompt_eval_count or 0


async def real_call(env: dict[str, str], host: str, client: ollama.Client) -> dict[str, Any]:
    rec: dict[str, Any] = {}
    async with Client(params(env, ())) as mcp:
        tools = [to_ollama(t) for t in (await mcp.list_tools()).tools if t.name == "instance_check"]
        messages: list[Any] = [
            {"role": "system", "content": SYSTEM},
            {
                "role": "user",
                "content": (
                    "Which ServiceNow instance are we connected to, and which release is it on?"
                ),
            },
        ]
        opts = {"num_ctx": NUM_CTX, "seed": 1}
        first = client.chat(model=MODEL, messages=messages, tools=tools, options=opts)
        calls = list(first.message.tool_calls or [])
        rec["tool_calls"] = [
            {"name": c.function.name, "arguments": dict(c.function.arguments)} for c in calls
        ]
        messages.append(first.message)
        executed = False
        for call in calls:
            if call.function.name != "instance_check" or executed:
                messages.append(
                    {"role": "tool", "tool_name": call.function.name, "content": "not executed"}
                )
                continue
            executed = True
            res = await mcp.call_tool("instance_check", dict(call.function.arguments))
            text = (
                json.dumps(res.structured_content) if res.structured_content else str(res.content)
            )
            if res.is_error and ("AUTH" in text.upper() or "401" in text):
                raise AuthStop(
                    "switchboard reported an authentication failure; stopping (one-401 rule)"
                )
            rec["tool_is_error"] = res.is_error
            rec["tool_result_redacted"] = text.replace(host, "<pdi>")[:1500]
            messages.append({"role": "tool", "tool_name": "instance_check", "content": text})
        if executed:
            final = client.chat(model=MODEL, messages=messages, tools=tools, options=opts)
            rec["final_answer_redacted"] = (final.message.content or "").replace(host, "<pdi>")
        rec["success"] = executed and not rec.get("tool_is_error", True)
    return rec


def main() -> None:
    env = load_env(REPO / ".env")
    require(
        env, "SN_INSTANCE_URL", "SN_ALLOWED_HOST", "SN_USERNAME", "SN_PASSWORD", "SWITCHBOARD_BIN"
    )
    host = check_pdi_url(env["SN_INSTANCE_URL"], env["SN_ALLOWED_HOST"])
    sb_dir = Path(env["SWITCHBOARD_BIN"]).resolve().parents[1]
    commit = subprocess.run(  # noqa: S603 - fixed argv
        ["git", "-C", str(sb_dir), "rev-parse", "--short", "HEAD"],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()
    out: dict[str, Any] = {"switchboard_commit": commit, "model": MODEL}

    # 1. Tool lists per tier set.
    names_by_set: dict[str, list[str]] = {}
    all_tools: list[Any] = []
    for label, tiers in TIER_SETS.items():
        tools = anyio.run(list_tools, env, tiers)
        names_by_set[label] = sorted(t.name for t in tools)
        if label == "all-tiers":
            all_tools = tools
        print(f"{label:<18} tiers={','.join(tiers) or '-':<26} tools={len(tools)}", flush=True)
    out["tool_counts"] = {k: len(v) for k, v in names_by_set.items()}
    out["missing_from_subsets"] = {
        fam: missing(names_by_set[fam], fam) for fam in FAMILIES if missing(names_by_set[fam], fam)
    }
    out["tool_names"] = names_by_set

    # 2. Prompt-token cost of the tool definitions for gemma4:12b.
    client = ollama.Client()
    by_name = {t.name: t for t in all_tools}
    base = prompt_tokens(client, None)
    costs: dict[str, int] = {}
    for fam in FAMILIES:
        chosen = [to_ollama(by_name[n]) for n in subset(names_by_set[fam], fam)]
        costs[fam] = prompt_tokens(client, chosen) - base
    full = prompt_tokens(client, [to_ollama(t) for t in all_tools])
    costs["full-catalogue"] = full - base
    out["full_catalogue_overflows_ctx"] = full >= int(NUM_CTX * 0.95)
    out["tool_tokens_gemma4_12b"] = {"baseline_prompt": base, **costs}
    for k, v in costs.items():
        print(f"tokens {k:<18} {v}", flush=True)

    # 3. One real read-only call.
    try:
        out["real_call"] = anyio.run(real_call, env, host, client)
    except AuthStop as exc:
        out["real_call"] = {"stopped": str(exc)}
    client.generate(model=MODEL, prompt="", keep_alive=0)
    print("real call:", json.dumps(out["real_call"], indent=2)[:2000])

    dest = REPO / "runs" / "spike"
    dest.mkdir(parents=True, exist_ok=True)
    path = dest / f"m2-switchboard-{time.strftime('%Y%m%d-%H%M%S')}.json"
    path.write_text(json.dumps(out, indent=2, default=str), encoding="utf-8")
    print(f"wrote {path}")


if __name__ == "__main__":
    sys.exit(main())
