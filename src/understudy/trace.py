"""Trace schema and JSONL writer with redaction (SPEC §6).

One run = `runs/<run_id>.jsonl` (events) + `runs/<run_id>.meta.json`. Secret values
(passwords, API keys) are replaced before anything is written.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Literal, cast

from pydantic import BaseModel, Field

REDACTED = "[redacted]"


class Redactor:
    """Replaces known secret values anywhere in strings, dicts and lists."""

    def __init__(self, secrets: list[str] | None = None) -> None:
        # Longest first so a secret that contains another is replaced whole.
        self._secrets = sorted({s for s in (secrets or []) if len(s) >= 4}, key=len, reverse=True)

    def text(self, value: str) -> str:
        for secret in self._secrets:
            value = value.replace(secret, REDACTED)
        return value

    def any(self, value: Any) -> Any:
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, dict):
            items = cast(dict[Any, Any], value).items()
            return {str(k): self.any(v) for k, v in items}
        if isinstance(value, list | tuple):
            return [self.any(v) for v in cast(list[Any], value)]
        return value


RunStatus = Literal["completed", "limit_exceeded", "model_error", "harness_error"]


class RunMeta(BaseModel):
    """Everything needed to reproduce or audit a run (SPEC §6)."""

    run_id: str
    task_id: str
    split: str
    family: str
    model: str
    role: Literal["teacher", "student", "ceiling", "judge", "smoke"]
    condition: str
    skill_version: str | None = None
    skill_sha256: str | None = None
    system_prompt_sha256: str
    tool_subset: list[str]
    tool_subset_sha256: str
    tool_server: str
    tool_server_version: str | None = None
    harness_commit: str | None = None
    settings: dict[str, Any] = Field(default_factory=dict[str, Any])
    limits: dict[str, Any] = Field(default_factory=dict[str, Any])
    started_at: float
    ended_at: float | None = None
    status: RunStatus | None = None
    status_detail: str | None = None
    totals: dict[str, Any] = Field(default_factory=dict[str, Any])
    context: dict[str, Any] = Field(default_factory=dict[str, Any])  # run tag, fixture records
    grade: dict[str, Any] | None = None  # set by `understudy grade`


class TraceWriter:
    """Appends redacted events to `<dir>/<run_id>.jsonl` and writes the meta file."""

    def __init__(self, directory: Path, run_id: str, redactor: Redactor) -> None:
        directory.mkdir(parents=True, exist_ok=True)
        self.events_path = directory / f"{run_id}.jsonl"
        self.meta_path = directory / f"{run_id}.meta.json"
        self._redact = redactor
        self._seq = 0

    def event(self, kind: str, **data: Any) -> None:
        self._seq += 1
        record = {"seq": self._seq, "t": round(time.time(), 3), "kind": kind, **data}
        line = json.dumps(self._redact.any(record), ensure_ascii=False, default=str)
        with self.events_path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")

    def write_meta(self, meta: RunMeta) -> None:
        data = self._redact.any(meta.model_dump(mode="json"))
        self.meta_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
