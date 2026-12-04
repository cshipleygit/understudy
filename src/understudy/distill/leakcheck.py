"""Leakage scanner for skills (SPEC §7.4 item 2).

A skill fails if it contains, from any **test** task:
- an 8-word span of the prompt that no train task's prompt also contains, or
- a distinctive value (answer-key values, fixture text values) that no train task contains
  and that isn't public platform vocabulary listed for the family.

Comparison is case-insensitive on normalised text (punctuation dropped, whitespace
collapsed). Values shorter than 4 characters and plain small numbers are ignored: they
can't identify a task.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from understudy.tasks.schema import Task

SPAN_WORDS = 8
_WORD = re.compile(r"[a-z0-9_]+")


@dataclass(frozen=True)
class Hit:
    kind: str  # "span" or "value"
    task_id: str
    text: str


def normalise(text: str) -> str:
    return " ".join(_WORD.findall(text.lower()))


def spans(text: str, n: int = SPAN_WORDS) -> set[str]:
    words = normalise(text).split()
    return {" ".join(words[i : i + n]) for i in range(len(words) - n + 1)}


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]  # pyright: ignore[reportUnknownVariableType]
    if isinstance(value, int | float) and not isinstance(value, bool):
        return [str(value)]
    return []


def _meaningful(s: str) -> bool:
    n = normalise(s)
    if len(n) < 4:
        return False
    return not (n.isdigit() and len(n) <= 3)


def _task_text(task: Task) -> str:
    parts = [task.prompt, *_strings(task.answer_key)]
    for fx in task.fixtures:
        parts.extend(_strings(fx.values))
    for check in task.checks:
        parts.extend(_strings(check.model_dump()))
    return normalise(" ".join(parts))


def distinctive_values(
    test: Task, train: list[Task], public: frozenset[str] = frozenset()
) -> set[str]:
    train_text = " ".join(_task_text(t) for t in train)
    candidates = _strings(test.answer_key)
    for fx in test.fixtures:
        candidates.extend(_strings(fx.values))
    allowed = {normalise(p) for p in public}
    return {
        normalise(c)
        for c in candidates
        if _meaningful(c) and normalise(c) not in train_text and normalise(c) not in allowed
    }


def scan(
    skill_text: str,
    test_tasks: list[Task],
    train_tasks: list[Task],
    public: frozenset[str] = frozenset(),
) -> list[Hit]:
    """`public`: platform vocabulary a skill may name (e.g. valid choice values), from
    `tasks/<family>/public_values.yaml`. It is listed openly, so it can be reviewed."""
    skill = normalise(skill_text)
    skill_spans = spans(skill_text)
    train_spans: set[str] = set()
    for t in train_tasks:
        train_spans |= spans(t.prompt)
    hits: list[Hit] = []
    for task in test_tasks:
        for s in sorted((spans(task.prompt) - train_spans) & skill_spans):
            hits.append(Hit("span", task.id, s))
        for v in sorted(distinctive_values(task, train_tasks, public)):
            if re.search(rf"(?<![a-z0-9_]){re.escape(v)}(?![a-z0-9_])", skill):
                hits.append(Hit("value", task.id, v))
    return hits
