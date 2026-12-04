"""Task YAML schema (SPEC §4.6).

A task is what the model sees (`prompt`), what must exist before it starts (`fixtures`),
and how the PDI is checked afterwards (`checks`, optional `judge`). Values in fixtures
and checks may use `{fixtures.<name>.<field>}` placeholders filled at run time (for
example a fixture's new sys_id) and `{run.tag}` for the run's unique tag.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Split = Literal["train", "test"]
Tier = Literal["write", "elevated", "atf", "cmdb_write"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Fixture(_Strict):
    """A record created before the run and deleted after it, or (with `lookup`) an existing
    record found by an encoded query: exactly one must match, and it is never changed."""

    name: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$")]
    table: str
    values: dict[str, Any] = Field(default_factory=dict[str, Any])
    lookup: str | None = None

    @model_validator(mode="after")
    def _one_kind(self) -> Fixture:
        if (self.lookup is None) == (not self.values):
            raise ValueError(f"fixture {self.name}: give either values (create) or lookup (find)")
        return self


class _Check(_Strict):
    id: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$")]
    weight: Annotated[float, Field(gt=0)] = 1.0
    description: str = ""


class RecordExists(_Check):
    type: Literal["record_exists"]
    table: str
    query: str  # encoded query


class RecordAbsent(_Check):
    type: Literal["record_absent"]
    table: str
    query: str


class FieldEquals(_Check):
    type: Literal["field_equals"]
    table: str
    query: str  # must match exactly one record
    field: str
    value: str
    display: bool = False  # compare the display value instead of the raw value


class FieldIn(_Check):
    type: Literal["field_in"]
    table: str
    query: str
    field: str
    values: list[str]
    display: bool = False


class CountEquals(_Check):
    type: Literal["count_equals"]
    table: str
    query: str
    count: Annotated[int, Field(ge=0)]


class ScriptEffect(_Check):
    """Behavioural check (F3): the grader inserts a record, optionally updates it, then
    reads the effect a business rule should have had.

    The insert carries `[understudy-grade]` in a text field (with `{run.tag}`, so it is
    unique). The record is always deleted afterwards; if a rule blocks that delete,
    cleanup's creator scan removes it after the rules are gone.
    - `refused`: the last write must be rejected (an abort action: HTTP 403). A refused
      insert must leave no record; after a refused update, `expect` describes the record
      as it must still be.
    - `expect`: raw field values; `note_contains` / `notes`: the record's work notes.
    - `settle_s`: fixed wait before the first read (a negative case for an async rule);
      `wait_s`: keep re-reading once a second, up to this long, until everything holds.
    """

    type: Literal["script_effect"]
    table: str
    insert: dict[str, Any]
    update: dict[str, Any] | None = None
    refused: bool = False
    expect: dict[str, str] = Field(default_factory=dict[str, str])
    note_contains: str | None = None
    notes: Annotated[int, Field(ge=0)] | None = None
    settle_s: Annotated[float, Field(ge=0, le=30)] = 0.0
    wait_s: Annotated[int, Field(ge=0, le=60)] = 0

    @model_validator(mode="after")
    def _consistent(self) -> ScriptEffect:
        refused_insert = self.refused and self.update is None
        has_effect = bool(self.expect) or self.note_contains is not None or self.notes is not None
        if refused_insert and has_effect:
            raise ValueError("a refused insert leaves no record: nothing to expect on it")
        if not refused_insert and not has_effect:
            raise ValueError("script_effect needs expect, note_contains or notes")
        return self


class SharedNewProblem(_Check):
    """F1 problem creation: every listed incident has the same parent, and that parent is a
    problem record that isn't one of `not_problems` (the problems that already existed)."""

    type: Literal["shared_new_problem"]
    incidents: Annotated[list[str], Field(min_length=2)]  # incident sys_ids (placeholders)
    not_problems: list[str] = Field(default_factory=list[str])


class FieldSequence(_Check):
    """F2 form order: the records matching `query`, sorted by `order_by`, have exactly these
    `field` values in this order (e.g. variable names in form order, choice values)."""

    type: Literal["field_sequence"]
    table: str
    query: str
    field: str
    values: Annotated[list[str], Field(min_length=1)]
    order_by: str = "order"


class CapturedInUpdateSet(_Check):
    """F2 update-set discipline: every record matching `query` (at least one) has a
    `sys_update_xml` row (`name` ends with `_<sys_id>`) in a non-default update set."""

    type: Literal["captured_in_update_set"]
    table: str
    query: str


class AtfStep(_Strict):
    """One expected ATF step: its step config's name and the inputs to compare (by element)."""

    config: str
    inputs: dict[str, str] = Field(default_factory=dict[str, str])


class AtfSteps(_Check):
    """F4 test shape: the one `sys_atf_test` matching `test` has exactly these active steps,
    in order, by step config name; unless `configs_only`, each listed input matches too.

    Input values: `field_values` (field values or conditions) compare as sets of `^`-joined
    terms, every expected term present (`EQ` ignored; `field=*` means any `field=` term); any
    other input must be equal. In both, `step:N` stands for a reference to the record step N
    (1-based) outputs (`record_id`), and `step:N.<output>` for another of its outputs.
    """

    type: Literal["atf_steps"]
    test: str
    steps: Annotated[list[AtfStep], Field(min_length=1)]
    configs_only: bool = False


class AtfTestPassed(_Check):
    """F4 run: the one `sys_atf_test` matching `test` has a result, the newest is `success`,
    and the test, its steps and their input values weren't changed after that run began."""

    type: Literal["atf_test_passed"]
    test: str


Check = Annotated[
    RecordExists
    | RecordAbsent
    | FieldEquals
    | FieldIn
    | CountEquals
    | ScriptEffect
    | SharedNewProblem
    | FieldSequence
    | CapturedInUpdateSet
    | AtfSteps
    | AtfTestPassed,
    Field(discriminator="type"),
]


class Judge(_Strict):
    rubric: str  # path relative to the repo, e.g. rubrics/F1-note.md
    weight: Annotated[float, Field(gt=0)] = 1.0
    threshold: Annotated[float, Field(ge=0, le=1)] = 0.7
    context_query: dict[str, str] = Field(default_factory=dict[str, str])  # table -> query


class Task(_Strict):
    id: Annotated[str, Field(pattern=r"^F[0-9]-T[0-9]{2}$")]
    family: str
    split: Split
    prompt: Annotated[str, Field(min_length=20)]
    tiers: list[Tier] = Field(default_factory=list[Tier])
    fixtures: list[Fixture] = Field(default_factory=list[Fixture])
    checks: Annotated[list[Check], Field(min_length=1)]
    judge: Judge | None = None
    answer_key: dict[str, Any] = Field(default_factory=dict[str, Any])  # for leakcheck

    @model_validator(mode="after")
    def _unique_ids(self) -> Task:
        ids = [c.id for c in self.checks]
        if len(ids) != len(set(ids)):
            raise ValueError("check ids must be unique within a task")
        names = [f.name for f in self.fixtures]
        if len(names) != len(set(names)):
            raise ValueError("fixture names must be unique within a task")
        if not self.id.startswith(self.family[:2]):
            raise ValueError(f"task id {self.id} doesn't belong to family {self.family}")
        return self
