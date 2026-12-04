"""Loads tasks and enforces the train/test split (SPEC §4.6, §7.1).

`tasks/split.yaml` is the only source of truth for the split. Every task file's own
`split` must agree with it, and the teacher and the distiller can only ever load
train tasks (leakage control, SPEC §7.4 item 1).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal, cast

import yaml

from understudy.tasks.schema import Split, Task

Role = Literal["teacher", "distiller", "student", "ceiling", "grader", "leakcheck"]
TRAIN_ONLY: frozenset[str] = frozenset({"teacher", "distiller"})


class TaskError(RuntimeError):
    """A task file is invalid, or a role asked for tasks it may not see."""


def _read_yaml(path: Path) -> Any:
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise TaskError(f"{path}: not valid YAML: {exc}") from exc


def load_split(root: Path) -> dict[str, Split]:
    """`split.yaml`: {train: [ids], test: [ids]} -> {id: split}. No id may be in both."""
    raw: object = _read_yaml(root / "split.yaml")
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise TaskError("split.yaml must map 'train' and 'test' to lists of task ids")
    data = cast(dict[str, list[Any] | None], raw)
    out: dict[str, Split] = {}
    split: Split
    for split in ("train", "test"):
        for task_id in data.get(split) or []:
            if task_id in out:
                raise TaskError(f"split.yaml lists {task_id} in both train and test")
            out[str(task_id)] = split
    return out


def load_tasks(root: Path, *, role: Role, family: str | None = None) -> list[Task]:
    """All tasks under `root` (one directory per family), checked against split.yaml.

    Roles in TRAIN_ONLY get train tasks only; asking for a family's tasks as the
    teacher never returns a test task, whatever the task files say.
    """
    split = load_split(root)
    tasks: list[Task] = []
    seen: set[str] = set()
    for path in sorted(root.glob("F*/F[0-9]-T[0-9][0-9].yaml")):
        try:
            task = Task.model_validate(_read_yaml(path))
        except ValueError as exc:
            raise TaskError(f"{path}: {exc}") from exc
        if task.id in seen:
            raise TaskError(f"duplicate task id {task.id}")
        seen.add(task.id)
        if task.id not in split:
            raise TaskError(f"{task.id} is not listed in split.yaml")
        if split[task.id] != task.split:
            raise TaskError(f"{task.id}: file says {task.split}, split.yaml says {split[task.id]}")
        if family is not None and task.family != family:
            continue
        if role in TRAIN_ONLY and task.split != "train":
            continue
        tasks.append(task)
    missing = set(split) - seen
    if missing:
        raise TaskError(f"split.yaml lists tasks with no file: {', '.join(sorted(missing))}")
    return tasks


def get_task(root: Path, task_id: str, *, role: Role) -> Task:
    for task in load_tasks(root, role="grader"):
        if task.id == task_id:
            if role in TRAIN_ONLY and task.split != "train":
                raise TaskError(f"role '{role}' may not load test task {task_id}")
            return task
    raise TaskError(f"no task {task_id}")
