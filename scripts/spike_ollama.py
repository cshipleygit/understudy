"""M2 spike: each student x num_ctx against the mock MCP server.

Answers SPEC §3.2 / §10 [verify] items: VRAM use and CPU spill per context size, tokens/s,
whether the model makes a valid tool call and uses the result, the tool-call and thinking
response shapes, and whether a fixed seed reproduces output.

Usage: uv run python scripts/spike_ollama.py [--models m1 m2] [--ctx 16384 32768]
Writes runs/spike/m2-<time>.json (gitignored) and prints a summary table.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import anyio
import ollama
from mcp import Client, StdioServerParameters

from understudy.tools.convert import to_ollama

REPO = Path(__file__).resolve().parents[1]
MODELS = ["gemma4:12b", "qwen3.5:9b", "qwen3.5:4b"]
SYSTEM = (
    "You are a ServiceNow administrator working on a developer instance. "
    "Use the tools to look things up; never guess. "
    "When you have the answer, reply in one or two sentences."
)
QUESTION = "What is the short description of incident INC0000042, and what is its priority?"
EXPECT = "email client crashes"


def gpu_used_mib() -> int:
    out = subprocess.run(
        ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
    )
    return int(out.stdout.strip().splitlines()[0])


def unload(client: ollama.Client, model: str) -> None:
    client.generate(model=model, prompt="", keep_alive=0)
    time.sleep(2)


def shape_of(resp: ollama.ChatResponse) -> dict[str, Any]:
    msg = resp.message
    calls = [
        {"name": c.function.name, "arguments": dict(c.function.arguments)}
        for c in (msg.tool_calls or [])
    ]
    eval_s = (resp.eval_duration or 0) / 1e9
    return {
        "content": msg.content or "",
        "thinking_chars": len(msg.thinking or ""),
        "tool_calls": calls,
        "prompt_tokens": resp.prompt_eval_count,
        "output_tokens": resp.eval_count,
        "tokens_per_s": round((resp.eval_count or 0) / eval_s, 1) if eval_s else None,
        "done_reason": resp.done_reason,
    }


async def run_one(client: ollama.Client, model: str, num_ctx: int) -> dict[str, Any]:
    rec: dict[str, Any] = {"model": model, "num_ctx": num_ctx}
    params = StdioServerParameters(
        command=sys.executable, args=["-m", "mock_mcp.server"], cwd=str(REPO)
    )
    async with Client(params) as mcp:
        tools = [to_ollama(t) for t in (await mcp.list_tools()).tools]
        known = {t["function"]["name"] for t in tools}
        opts = {"num_ctx": num_ctx, "seed": 1}
        messages: list[Any] = [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": QUESTION},
        ]

        rec["vram_before_mib"] = gpu_used_mib()
        t0 = time.perf_counter()
        first = client.chat(model=model, messages=messages, tools=tools, options=opts)
        rec["first_call_s"] = round(time.perf_counter() - t0, 1)
        rec["first"] = shape_of(first)
        rec["vram_loaded_mib"] = gpu_used_mib()
        for m in client.ps().models:
            if m.model == model or m.name == model:
                rec["ps"] = {
                    "size_mib": (m.size or 0) // 2**20,
                    "size_vram_mib": (m.size_vram or 0) // 2**20,
                    "context_length": m.context_length,
                }
                rec["cpu_spill"] = (m.size_vram or 0) < (m.size or 0)

        # Execute the tool calls through MCP and let the model answer.
        results = []
        valid = bool(first.message.tool_calls)
        messages.append(first.message)
        for call in first.message.tool_calls or []:
            name = call.function.name
            if name not in known:
                valid = False
                results.append({"name": name, "error": "unknown tool"})
                messages.append({"role": "tool", "tool_name": name, "content": "unknown tool"})
                continue
            res = await mcp.call_tool(name, dict(call.function.arguments))
            valid = valid and not res.is_error
            payload = (
                json.dumps(res.structured_content) if res.structured_content else str(res.content)
            )
            results.append({"name": name, "is_error": res.is_error})
            messages.append({"role": "tool", "tool_name": name, "content": payload})
        rec["tool_results"] = results
        rec["valid_tool_call"] = valid
        if first.message.tool_calls:
            second = client.chat(model=model, messages=messages, tools=tools, options=opts)
            rec["final"] = shape_of(second)
            rec["answer_correct"] = EXPECT in (second.message.content or "").lower()

        # Seed reproducibility: same request, same seed.
        again = client.chat(model=model, messages=messages[:2], tools=tools, options=opts)
        a, b = shape_of(first), shape_of(again)
        rec["seed_reproducible"] = (a["content"], a["tool_calls"]) == (
            b["content"],
            b["tool_calls"],
        )

        # Thinking switched off explicitly.
        try:
            nothink = client.chat(
                model=model, messages=messages[:2], tools=tools, options=opts, think=False
            )
            rec["think_false"] = shape_of(nothink)
        except ollama.ResponseError as exc:
            rec["think_false"] = {"error": str(exc)}
    unload(client, model)
    return rec


def main() -> None:
    ap = argparse.ArgumentParser(
        description="M2 spike: students x num_ctx against the mock MCP server."
    )
    ap.add_argument("--models", nargs="+", default=MODELS)
    ap.add_argument("--ctx", nargs="+", type=int, default=[16384, 32768])
    args = ap.parse_args()

    client = ollama.Client()
    out: list[dict[str, Any]] = []
    for model in args.models:
        for num_ctx in args.ctx:
            print(f"-- {model} @ {num_ctx}", flush=True)
            try:
                out.append(anyio.run(run_one, client, model, num_ctx))
            except Exception as exc:  # spike: record and keep going
                out.append({"model": model, "num_ctx": num_ctx, "error": repr(exc)})

    dest = REPO / "runs" / "spike"
    dest.mkdir(parents=True, exist_ok=True)
    path = dest / f"m2-{time.strftime('%Y%m%d-%H%M%S')}.json"
    path.write_text(json.dumps(out, indent=2, default=str), encoding="utf-8")

    print(f"\nwrote {path}\n")
    hdr = (
        "model        ctx    VRAM MiB  spill  tok/s  tool-call  answer  seed  thinking(default/off)"
    )
    print(hdr)
    for r in out:
        if "error" in r:
            print(f"{r['model']:<12} {r['num_ctx']:<6} ERROR {r['error'][:80]}")
            continue
        tf = r.get("think_false", {})
        print(
            f"{r['model']:<12} {r['num_ctx']:<6} {r['vram_loaded_mib']:<9} "
            f"{r.get('cpu_spill')!s:<6} "
            f"{r['first']['tokens_per_s']!s:<6} {r['valid_tool_call']!s:<10} "
            f"{r.get('answer_correct')!s:<7} {r['seed_reproducible']!s:<5} "
            f"{r['first']['thinking_chars']}/{tf.get('thinking_chars', tf.get('error', '?'))}"
        )


if __name__ == "__main__":
    main()
