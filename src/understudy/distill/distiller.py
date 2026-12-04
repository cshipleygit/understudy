"""Train traces to a versioned SKILL.md (SPEC §7.1-7.3).

Inputs are the family's **teacher** runs on **train** tasks only: every trace's task is
re-loaded with the distiller role, which refuses test tasks (leakage control, SPEC §7.4).
Successful runs come first; up to two unsuccessful ones are added because errors teach.
The output is validated (frontmatter, the five sections, the token limit) and written with
a PROVENANCE.json; nothing about test tasks ever enters the prompt.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

import yaml

from understudy.tasks.loader import TaskError, get_task

PROMPT_PATH = Path(__file__).resolve().parents[1] / "prompts" / "distill_v1.md"
PROMPT_VERSION = "distill-v1.1"
SECTIONS = (
    "## When to use it",
    "## Tool-call order",
    "## Required fields and their valid values",
    "## Common errors and how to recover",
    "## Final checklist",
)
NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
MAX_RESULT_CHARS = 600
MAX_FAILED = 2


@dataclass
class Trace:
    run_id: str
    task_id: str
    success: bool
    partial: float
    events: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    meta: dict[str, Any] = field(default_factory=dict[str, Any])


def collect(runs_dir: Path, tasks_root: Path, family: str, teacher_model: str) -> list[Trace]:
    """Teacher traces on train tasks: successes first, then up to MAX_FAILED others."""
    good: list[Trace] = []
    bad: list[Trace] = []
    for meta_path in sorted(runs_dir.glob("*.meta.json")):
        meta: dict[str, Any] = json.loads(meta_path.read_text(encoding="utf-8"))
        if meta.get("family") != family or meta.get("model") != teacher_model:
            continue
        if meta.get("role") != "teacher" or meta.get("split") != "train" or not meta.get("grade"):
            continue
        try:
            get_task(tasks_root, meta["task_id"], role="distiller")  # raises for test tasks
        except TaskError:
            continue
        events_path = runs_dir / f"{meta['run_id']}.jsonl"
        events = [json.loads(line) for line in events_path.read_text(encoding="utf-8").splitlines()]
        grade = meta["grade"]
        t = Trace(
            meta["run_id"],
            meta["task_id"],
            bool(grade["success"]),
            float(grade["partial"]),
            events,
            meta,
        )
        (good if t.success else bad).append(t)
    bad.sort(key=lambda t: -t.partial)
    return good + bad[:MAX_FAILED]


def _short(text: str, limit: int = MAX_RESULT_CHARS) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[:limit] + " …"


def compact(trace: Trace, n: int) -> str:
    """One trace as compact text: the incident line of the prompt, each turn's thinking,
    calls and shortened results, the final message and the grade."""
    lines = [
        f"### Trace {n}: training task {trace.task_id}, "
        f"{'succeeded' if trace.success else f'partial {trace.partial:.2f}'}"
    ]
    for e in trace.events:
        kind = e.get("kind")
        if kind == "start":
            first = str(e.get("prompt", "")).split("\n\n", 1)[0]
            lines.append(f"Task: {_short(first, 400)}")
        elif kind == "turn":
            if e.get("thinking"):
                lines.append(f"Turn {e['n']} thinking: {_short(e['thinking'], 500)}")
            for c in e.get("tool_calls", []):
                args = json.dumps(c.get("arguments", {}), ensure_ascii=False)
                lines.append(f"  call {c['name']}({args})")
            if not e.get("tool_calls") and e.get("text"):
                lines.append(f"Final message: {_short(e['text'], 800)}")
        elif kind == "tool_result":
            flag = " ERROR" if e.get("is_error") else ""
            lines.append(f"  -> {e['name']}{flag}: {_short(e.get('content', ''))}")
    checks = trace.meta.get("grade", {}).get("checks", [])
    passed = [c["id"] for c in checks if c["passed"]]
    failed = [c["id"] for c in checks if not c["passed"]]
    lines.append(f"Grade: passed {passed}; failed {failed or 'none'}")
    return "\n".join(lines)


def guide_text(trace: Trace) -> str:
    """The policy block of the task prompt (identical across a family's tasks)."""
    for e in trace.events:
        if e.get("kind") == "start":
            parts = str(e.get("prompt", "")).split("\n\n", 1)
            return parts[1].strip() if len(parts) > 1 else ""
    return ""


def build_prompt(traces: list[Trace], name: str, limit: int) -> str:
    template = PROMPT_PATH.read_text(encoding="utf-8")
    return (
        template.replace("{name}", name)
        .replace("{limit}", str(limit))
        .replace("{words}", str(int(limit * 0.5)))
        .replace("{guide}", guide_text(traces[0]))
        .replace("{traces}", "\n\n".join(compact(t, i + 1) for i, t in enumerate(traces)))
    )


def strip_fences(text: str) -> str:
    text = text.strip()
    m = re.match(r"^```[a-zA-Z]*\n(.*)\n```$", text, flags=re.S)
    return m.group(1).strip() if m else text


def validate(skill: str, name: str) -> list[str]:
    """Format problems (an empty list means valid). Token size is checked separately."""
    problems: list[str] = []
    m = re.match(r"^---\n(.*?)\n---\n", skill, flags=re.S)
    if not m:
        return ["no YAML frontmatter"]
    try:
        front: object = yaml.safe_load(m.group(1)) or {}
    except yaml.YAMLError as exc:
        return [f"frontmatter is not valid YAML: {exc}"]
    if not isinstance(front, dict):
        return ["frontmatter is not a mapping"]
    fm = {str(k): v for k, v in cast(dict[Any, Any], front).items()}
    got_name = str(fm.get("name", ""))
    if got_name != name or not NAME_RE.match(got_name) or len(got_name) > 64:
        problems.append(f"frontmatter name must be {name!r}")
    if any(w in got_name for w in ("anthropic", "claude")):
        problems.append("name may not contain 'anthropic' or 'claude'")
    desc = str(fm.get("description", ""))
    if not desc or len(desc) > 1024:
        problems.append("description must be 1-1024 characters")
    positions = [skill.find(s) for s in SECTIONS]
    if any(p < 0 for p in positions):
        problems.append(
            f"missing sections: {[s for s, p in zip(SECTIONS, positions, strict=True) if p < 0]}"
        )
    elif positions != sorted(positions):
        problems.append("sections are out of order")
    return problems


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
