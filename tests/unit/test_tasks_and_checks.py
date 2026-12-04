"""Task schema, split enforcement, placeholders, checks and grading (no network)."""

from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from understudy.grading.checks import GRADE_PREFIX, JudgeScore, evaluate, grade
from understudy.pdi.client import PdiError
from understudy.tasks.fixtures import RunContext, TemplateError, create_fixtures
from understudy.tasks.loader import TaskError, get_task, load_tasks
from understudy.tasks.schema import Task


def task_dict(task_id: str = "F1-T01", split: str = "train", **extra: Any) -> dict[str, Any]:
    d: dict[str, Any] = {
        "id": task_id,
        "family": "F1-incident",
        "split": split,
        "prompt": "Triage the incident about the printer on floor three.",
        "checks": [
            {"id": "exists", "type": "record_exists", "table": "incident", "query": "number=X"}
        ],
    }
    d.update(extra)
    return d


# ---------------------------------------------------------------- schema


def test_schema_accepts_a_full_task() -> None:
    t = Task.model_validate(
        task_dict(
            fixtures=[{"name": "inc", "table": "incident", "values": {"short_description": "x"}}],
            checks=[
                {
                    "id": "a",
                    "type": "field_equals",
                    "table": "incident",
                    "query": "q",
                    "field": "priority",
                    "value": "1",
                },
                {
                    "id": "b",
                    "type": "field_in",
                    "table": "incident",
                    "query": "q",
                    "field": "category",
                    "values": ["network", "hardware"],
                },
                {"id": "c", "type": "count_equals", "table": "incident", "query": "q", "count": 0},
                {
                    "id": "d",
                    "type": "script_effect",
                    "table": "incident",
                    "insert": {"short_description": f"{GRADE_PREFIX} p1"},
                    "expect": {"priority": "1"},
                },
            ],
            judge={"rubric": "rubrics/F1-note.md"},
        )
    )
    assert [c.type for c in t.checks] == [
        "field_equals",
        "field_in",
        "count_equals",
        "script_effect",
    ]


@pytest.mark.parametrize(
    "bad",
    [
        {"id": "F1-1"},  # id format
        {"family": "F2-catalog"},  # id doesn't match family
        {"checks": []},  # at least one check
        {"checks": [{"id": "x", "type": "nope", "table": "t", "query": "q"}]},
        {"surprise": True},  # unknown key
        {
            "checks": [{"id": "u", "type": "script_effect", "table": "t", "insert": {"a": "x"}}]
        },  # nothing to expect
        {
            "checks": [
                {
                    "id": "r",
                    "type": "script_effect",
                    "table": "t",
                    "insert": {"a": "x"},
                    "refused": True,
                    "notes": 0,
                }
            ]
        },  # a refused insert leaves no record to look at
    ],
)
def test_schema_rejects_bad_tasks(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        Task.model_validate(task_dict(**bad))


# ---------------------------------------------------------------- loader / split


def write_tasks(root: Path, tasks: list[dict[str, Any]], split: dict[str, list[str]]) -> None:
    for t in tasks:
        d = root / t["family"]
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{t['id']}.yaml").write_text(yaml.safe_dump(t), encoding="utf-8")
    (root / "split.yaml").write_text(yaml.safe_dump(split), encoding="utf-8")


def test_teacher_never_sees_test_tasks(tmp_path: Path) -> None:
    write_tasks(
        tmp_path,
        [task_dict("F1-T01", "train"), task_dict("F1-T02", "test")],
        {"train": ["F1-T01"], "test": ["F1-T02"]},
    )
    assert [t.id for t in load_tasks(tmp_path, role="teacher")] == ["F1-T01"]
    assert [t.id for t in load_tasks(tmp_path, role="student")] == ["F1-T01", "F1-T02"]
    with pytest.raises(TaskError, match="may not load test task"):
        get_task(tmp_path, "F1-T02", role="distiller")


@pytest.mark.parametrize(
    ("tasks", "split", "msg"),
    [
        ([task_dict("F1-T01", "train")], {"train": [], "test": ["F1-T01"]}, "split.yaml says"),
        ([task_dict("F1-T01", "train")], {"train": []}, "not listed"),
        ([task_dict("F1-T01")], {"train": ["F1-T01"], "test": ["F1-T01"]}, "both"),
        ([task_dict("F1-T01")], {"train": ["F1-T01", "F1-T09"]}, "no file"),
    ],
)
def test_split_is_the_single_source_of_truth(
    tmp_path: Path, tasks: list[dict[str, Any]], split: dict[str, list[str]], msg: str
) -> None:
    write_tasks(tmp_path, tasks, split)
    with pytest.raises(TaskError, match=msg):
        load_tasks(tmp_path, role="grader")


# ---------------------------------------------------------------- fake PDI


class FakePdi:
    """In-memory stand-in for PdiClient. Queries are `field=value` joined by `^`."""

    user = "eval.user"

    def __init__(self) -> None:
        self.tables: dict[str, list[dict[str, Any]]] = {}
        self._n = 0
        self.deleted: list[str] = []

    def _match(self, row: dict[str, Any], query: str) -> bool:
        for part in filter(None, query.split("^")):
            if part.startswith("ORDERBY"):
                continue
            if "ENDSWITH" in part:
                k, _, v = part.partition("ENDSWITH")
                if not str(row.get(k, "")).endswith(v):
                    return False
                continue
            k, _, v = part.partition("=")
            if str(row.get(k, "")) != v:
                return False
        return True

    def query(self, table: str, query: str = "", **_: Any) -> list[dict[str, Any]]:
        if "BROKEN" in query:
            raise PdiError(400, "bad query")
        return [r for r in self.tables.get(table, []) if self._match(r, query)]

    def count(self, table: str, query: str = "") -> int:
        return len(self.query(table, query))

    def get(self, table: str, sys_id: str, **_: Any) -> dict[str, Any]:
        return next(r for r in self.tables[table] if r["sys_id"] == sys_id)

    def create(self, table: str, values: dict[str, Any]) -> dict[str, Any]:
        self._n += 1
        row = {"sys_id": f"{self._n:032x}", **values}
        if table == "incident" and str(values.get("impact")) == "1":
            row["priority"] = "1"  # a "business rule" the behavioural check can observe
        self.tables.setdefault(table, []).append(row)
        return row

    def update(self, table: str, sys_id: str, values: dict[str, Any]) -> dict[str, Any]:
        row = self.get(table, sys_id)
        row.update(values)
        if table == "incident" and str(values.get("urgency")) == "1":
            row["state"] = "2"
        return row

    def delete(self, table: str, sys_id: str) -> None:
        self.tables[table] = [r for r in self.tables[table] if r["sys_id"] != sys_id]
        self.deleted.append(sys_id)


def check(**d: Any) -> Any:
    return Task.model_validate(task_dict(checks=[d])).checks[0]


def test_fixtures_and_placeholders() -> None:
    pdi = FakePdi()
    task = Task.model_validate(
        task_dict(
            fixtures=[
                {"name": "grp", "table": "sys_user_group", "values": {"name": "Net {run.tag}"}},
                {
                    "name": "inc",
                    "table": "incident",
                    "values": {"assignment_group": "{fixtures.grp.sys_id}"},
                },
            ]
        )
    )
    ctx = RunContext(tag="r42")
    create_fixtures(pdi, task, ctx)  # type: ignore[arg-type]
    assert pdi.tables["sys_user_group"][0]["name"] == "Net r42"
    assert pdi.tables["incident"][0]["assignment_group"] == ctx.fixtures["grp"]["sys_id"]
    with pytest.raises(TemplateError):
        ctx.fill("{fixtures.nope.sys_id}")


def test_each_check_type_passes_and_fails() -> None:
    pdi = FakePdi()
    pdi.tables["incident"] = [{"sys_id": "a" * 32, "number": "INC1", "priority": "2"}]
    ctx = RunContext(tag="t")
    cases = [
        (check(id="e", type="record_exists", table="incident", query="number=INC1"), True),
        (check(id="e", type="record_exists", table="incident", query="number=INC9"), False),
        (check(id="a", type="record_absent", table="incident", query="number=INC9"), True),
        (
            check(
                id="f",
                type="field_equals",
                table="incident",
                query="number=INC1",
                field="priority",
                value="2",
            ),
            True,
        ),
        (
            check(
                id="f",
                type="field_equals",
                table="incident",
                query="number=INC1",
                field="priority",
                value="1",
            ),
            False,
        ),
        (
            check(
                id="i",
                type="field_in",
                table="incident",
                query="number=INC1",
                field="priority",
                values=["1", "2"],
            ),
            True,
        ),
        (check(id="c", type="count_equals", table="incident", query="", count=1), True),
        (check(id="b", type="record_exists", table="incident", query="BROKEN"), False),
    ]
    for c, want in cases:
        assert evaluate(c, pdi, ctx).passed is want, c  # type: ignore[arg-type]


class RulePdi(FakePdi):
    """FakePdi with stand-in business rules: a database incident gets urgency 2 and a work
    note; an insert whose text says "block" and a category change on an impact-1 incident
    are aborted (HTTP 403, nothing saved)."""

    def __init__(self, fail_delete: bool = False) -> None:
        super().__init__()
        self.fail_delete = fail_delete

    def create(self, table: str, values: dict[str, Any]) -> dict[str, Any]:
        if "block" in str(values.get("short_description", "")):
            raise PdiError(403, "Operation Failed")
        row = super().create(table, values)
        if values.get("category") == "database":
            row["urgency"] = "2"
            note = {
                "sys_id": "n" * 32,
                "element_id": row["sys_id"],
                "element": "work_notes",
                "value": "Routed for database review.",
            }
            self.tables.setdefault("sys_journal_field", []).append(note)
        return row

    def update(self, table: str, sys_id: str, values: dict[str, Any]) -> dict[str, Any]:
        if "category" in values and self.get(table, sys_id).get("impact") == "1":
            raise PdiError(403, "Operation Failed")
        return super().update(table, sys_id, values)

    def delete(self, table: str, sys_id: str) -> None:
        if self.fail_delete:
            raise PdiError(403, "Operation Failed")
        super().delete(table, sys_id)


def effect(**kw: Any) -> Any:
    return check(id="s", type="script_effect", table="incident", **kw)


def run_effect(pdi: FakePdi, c: Any, sleeps: list[float] | None = None) -> Any:
    log: list[float] = sleeps if sleeps is not None else []
    return evaluate(c, pdi, RunContext(tag="t1"), sleep=log.append)  # type: ignore[arg-type]


def test_script_effect_needs_the_prefix() -> None:
    res = run_effect(RulePdi(), effect(insert={"short_description": "x"}, notes=0))
    assert not res.passed and GRADE_PREFIX in res.detail


def test_script_effect_positive_and_negative_cases_and_cleanup() -> None:
    pdi = RulePdi()
    pos = effect(
        insert={"short_description": f"{GRADE_PREFIX} {{run.tag}} db", "category": "database"},
        expect={"urgency": "2"},
        note_contains="Routed for database review.",
        notes=1,
    )
    res = run_effect(pdi, pos)
    assert res.passed, res.detail
    assert pdi.tables["incident"] == []  # the grader's record is gone
    neg = effect(
        insert={"short_description": f"{GRADE_PREFIX} sw", "category": "software"}, notes=0
    )
    assert run_effect(pdi, neg).passed
    wrong = effect(
        insert={"short_description": f"{GRADE_PREFIX} sw", "category": "software"},
        note_contains="Routed",
    )
    res = run_effect(pdi, wrong)
    assert not res.passed and "no work note" in res.detail


def test_script_effect_refused_insert() -> None:
    pdi = RulePdi()
    blocked = effect(insert={"short_description": f"{GRADE_PREFIX} block me"}, refused=True)
    res = run_effect(pdi, blocked)
    assert res.passed and "nothing saved" in res.detail
    saved = effect(insert={"short_description": f"{GRADE_PREFIX} fine"}, refused=True)
    res = run_effect(pdi, saved)
    assert not res.passed and "want it refused" in res.detail
    assert pdi.tables["incident"] == []  # deleted even though the check failed
    unexpected = effect(insert={"short_description": f"{GRADE_PREFIX} block"}, notes=0)
    res = run_effect(pdi, unexpected)
    assert not res.passed and "insert refused" in res.detail


def test_script_effect_refused_update_keeps_the_record() -> None:
    pdi = RulePdi()
    c = effect(
        insert={"short_description": f"{GRADE_PREFIX} hi", "impact": "1", "category": "software"},
        update={"category": "network"},
        refused=True,
        expect={"category": "software"},
    )
    res = run_effect(pdi, c)
    assert res.passed, res.detail
    allowed = effect(
        insert={"short_description": f"{GRADE_PREFIX} lo", "impact": "3", "category": "software"},
        update={"category": "network"},
        refused=True,
        expect={"category": "software"},
    )
    res = run_effect(pdi, allowed)
    assert not res.passed and "want it refused" in res.detail
    assert pdi.tables["incident"] == []


class LatePdi(RulePdi):
    """An "async rule": the description appears on the fourth read."""

    def __init__(self) -> None:
        super().__init__()
        self.reads = 0

    def get(self, table: str, sys_id: str, **kw: Any) -> dict[str, Any]:
        row = super().get(table, sys_id, **kw)
        self.reads += 1
        if self.reads >= 4:
            row["description"] = "done"
        return row


def test_script_effect_waits_for_an_async_rule() -> None:
    sleeps: list[float] = []
    ins = {"short_description": f"{GRADE_PREFIX} a"}
    c = effect(insert=ins, expect={"description": "done"}, wait_s=10)
    assert run_effect(LatePdi(), c, sleeps).passed
    assert sleeps == [1.0, 1.0, 1.0]
    sleeps.clear()
    short = effect(insert=ins, expect={"description": "done"}, wait_s=2)
    assert not run_effect(LatePdi(), short, sleeps).passed and sleeps == [1.0, 1.0]
    sleeps.clear()
    negative = effect(insert=ins, notes=0, settle_s=8)
    assert run_effect(LatePdi(), negative, sleeps).passed and sleeps == [8]


def test_script_effect_survives_a_blocked_delete() -> None:
    pdi = RulePdi(fail_delete=True)
    c = effect(insert={"short_description": f"{GRADE_PREFIX} x"}, notes=0)
    assert run_effect(pdi, c).passed  # the record stays for cleanup's creator scan
    assert len(pdi.tables["incident"]) == 1


def test_grade_partial_and_judge() -> None:
    pdi = FakePdi()
    pdi.tables["incident"] = [{"sys_id": "c" * 32, "number": "INC3", "priority": "2"}]
    task = Task.model_validate(
        task_dict(
            checks=[
                {
                    "id": "ok",
                    "type": "record_exists",
                    "table": "incident",
                    "query": "number=INC3",
                    "weight": 2,
                },
                {
                    "id": "no",
                    "type": "field_equals",
                    "table": "incident",
                    "query": "number=INC3",
                    "field": "priority",
                    "value": "1",
                    "weight": 1,
                },
            ],
            judge={"rubric": "r.md", "weight": 1, "threshold": 0.7},
        )
    )
    g = grade(task, pdi, RunContext(tag="t"), JudgeScore(0.5, False, {}))  # type: ignore[arg-type]
    assert not g.success
    assert g.partial == pytest.approx((2 + 0.5) / 4)
    pdi.tables["incident"][0]["priority"] = "1"
    g2 = grade(task, pdi, RunContext(tag="t"), JudgeScore(1.0, True, {}))  # type: ignore[arg-type]
    assert g2.success and g2.partial == 1.0


def test_lookup_fixture_finds_one_existing_record_and_creates_nothing() -> None:
    pdi = FakePdi()
    pdi.tables["sys_user"] = [{"sys_id": "d" * 32, "name": "Abel Tuter"}]
    task = Task.model_validate(
        task_dict(
            fixtures=[
                {"name": "caller", "table": "sys_user", "lookup": "name=Abel Tuter"},
                {
                    "name": "inc",
                    "table": "incident",
                    "values": {"caller_id": "{fixtures.caller.sys_id}"},
                },
            ]
        )
    )
    ctx = RunContext(tag="t")
    create_fixtures(pdi, task, ctx)  # type: ignore[arg-type]
    assert len(pdi.tables["sys_user"]) == 1
    assert pdi.tables["incident"][0]["caller_id"] == "d" * 32
    missing = Task.model_validate(
        task_dict(fixtures=[{"name": "x", "table": "sys_user", "lookup": "name=Nobody"}])
    )
    with pytest.raises(TemplateError, match="0 matches"):
        create_fixtures(pdi, missing, RunContext(tag="t"))  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        Task.model_validate(task_dict(fixtures=[{"name": "y", "table": "t"}]))


def test_shared_new_problem() -> None:
    pdi = FakePdi()
    old_prb, new_prb = "e" * 32, "f" * 32
    pdi.tables["problem"] = [{"sys_id": old_prb}, {"sys_id": new_prb}]
    pdi.tables["incident"] = [
        {"sys_id": "1" * 32, "parent": new_prb},
        {"sys_id": "2" * 32, "parent": new_prb},
        {"sys_id": "3" * 32, "parent": new_prb},
    ]
    ctx = RunContext(tag="t")
    c = check(
        id="p",
        type="shared_new_problem",
        incidents=["1" * 32, "2" * 32, "3" * 32],
        not_problems=[old_prb],
    )
    assert evaluate(c, pdi, ctx).passed  # type: ignore[arg-type]
    pdi.tables["incident"][2]["parent"] = ""
    assert "no parent" in evaluate(c, pdi, ctx).detail  # type: ignore[arg-type]
    for row in pdi.tables["incident"]:
        row["parent"] = old_prb
    assert "already existed" in evaluate(c, pdi, ctx).detail  # type: ignore[arg-type]


def test_field_sequence() -> None:
    pdi = FakePdi()
    pdi.tables["item_option_new"] = [  # FakePdi keeps insertion order as the sort order
        {"sys_id": "1" * 32, "cat_item": "X", "name": "a", "order": "100"},
        {"sys_id": "2" * 32, "cat_item": "X", "name": "b", "order": "200"},
    ]
    ctx = RunContext(tag="t")

    def seq(values: list[str]) -> Any:
        return check(
            id="s",
            type="field_sequence",
            table="item_option_new",
            query="cat_item=X",
            field="name",
            values=values,
        )

    assert evaluate(seq(["a", "b"]), pdi, ctx).passed  # type: ignore[arg-type]
    assert not evaluate(seq(["b", "a"]), pdi, ctx).passed  # type: ignore[arg-type]
    assert not evaluate(seq(["a"]), pdi, ctx).passed  # type: ignore[arg-type]


def test_captured_in_update_set() -> None:
    pdi = FakePdi()
    a, b = "1" * 32, "2" * 32
    pdi.tables["item_option_new"] = [
        {"sys_id": a, "cat_item": "X"},
        {"sys_id": b, "cat_item": "X"},
    ]
    pdi.tables["sys_update_xml"] = [
        {"sys_id": "9" * 32, "name": f"item_option_new_{a}", "update_set.is_default": "false"},
        {"sys_id": "8" * 32, "name": f"item_option_new_{b}", "update_set.is_default": "true"},
    ]
    ctx = RunContext(tag="t")
    c = check(id="u", type="captured_in_update_set", table="item_option_new", query="cat_item=X")
    res = evaluate(c, pdi, ctx)  # type: ignore[arg-type]
    assert not res.passed and "1 of 2" in res.detail
    pdi.tables["sys_update_xml"][1]["update_set.is_default"] = "false"
    assert evaluate(c, pdi, ctx).passed  # type: ignore[arg-type]
    none = check(id="u", type="captured_in_update_set", table="item_option_new", query="cat_item=Y")
    assert "no matching" in evaluate(none, pdi, ctx).detail  # type: ignore[arg-type]


def test_clean_repeats_until_deletes_leave_nothing() -> None:
    from understudy.pdi.cleanup import clean

    class SpawningPdi(FakePdi):
        """Deleting an item writes a new update-xml row, as the PDI does."""

        def delete(self, table: str, sys_id: str) -> None:
            super().delete(table, sys_id)
            if table == "sc_cat_item":
                self.create("sys_update_xml", {"sys_created_by": self.user})

    pdi = SpawningPdi()
    pdi.create("sc_cat_item", {"sys_created_by": pdi.user})
    tables = ("sc_cat_item", "sys_update_xml")
    # FakePdi reads the window query's date part as "field missing", which these rows are
    found = clean(pdi, tables, "", dry_run=True)  # type: ignore[arg-type]
    assert len(found) == 1 and pdi.tables["sc_cat_item"]
    removed = clean(pdi, tables, "", dry_run=False)  # type: ignore[arg-type]
    assert len(removed) == 2
    assert not pdi.tables["sc_cat_item"] and not pdi.tables["sys_update_xml"]


def test_clean_empties_a_run_update_set_before_deleting_it() -> None:
    from understudy.pdi.cleanup import clean

    pdi = FakePdi()
    us = pdi.create("sys_update_set", {"sys_created_by": pdi.user})
    pdi.create("sys_update_xml", {"sys_created_by": "system", "update_set": us["sys_id"]})
    clean(pdi, ("sys_update_xml", "sys_update_set"), "", dry_run=False)  # type: ignore[arg-type]
    assert not pdi.tables["sys_update_set"] and not pdi.tables["sys_update_xml"]


def test_clean_retries_a_refused_delete_on_the_next_pass() -> None:
    from understudy.pdi.cleanup import clean
    from understudy.pdi.client import PdiError

    class OnceRefusingPdi(FakePdi):
        """The first delete of the update set fails (as the PDI did once, M14)."""

        refused = False

        def delete(self, table: str, sys_id: str) -> None:
            if table == "sys_update_set" and not self.refused:
                self.refused = True
                raise PdiError(403, "Operation Failed")
            super().delete(table, sys_id)

    pdi = OnceRefusingPdi()
    pdi.create("sys_update_set", {"sys_created_by": pdi.user})
    pdi.create("sc_cat_item", {"sys_created_by": pdi.user})
    tables = ("sc_cat_item", "sys_update_set")
    removed = clean(pdi, tables, "", dry_run=False, retry_wait_s=0)  # type: ignore[arg-type]
    assert pdi.refused and len(removed) == 2
    assert not pdi.tables["sys_update_set"] and not pdi.tables["sc_cat_item"]


def test_clean_leaves_a_record_it_can_never_delete_for_the_residue_scan() -> None:
    from understudy.pdi.cleanup import clean, scan
    from understudy.pdi.client import PdiError

    class RefusingPdi(FakePdi):
        def delete(self, table: str, sys_id: str) -> None:
            if table == "sys_update_set":
                raise PdiError(403, "Operation Failed")
            super().delete(table, sys_id)

    pdi = RefusingPdi()
    pdi.create("sys_update_set", {"sys_created_by": pdi.user})
    pdi.create("sc_cat_item", {"sys_created_by": pdi.user})
    tables = ("sc_cat_item", "sys_update_set")
    removed = clean(pdi, tables, "", dry_run=False, retry_wait_s=0, patience_s=0)  # type: ignore[arg-type]
    assert [r.table for r in removed] == ["sc_cat_item"]
    assert [r.table for r in scan(pdi, tables, "")] == ["sys_update_set"]  # type: ignore[arg-type]


# ---------------------------------------------------------------- F4 ATF checks


def _atf_pdi() -> tuple[FakePdi, str, list[str]]:
    """A test with Record Insert → Record Validation (validation reads the insert's record)."""
    pdi = FakePdi()
    test = "a" * 32
    ins, val = "1" * 32, "2" * 32
    cfg_ins, cfg_val = "c1".ljust(32, "0"), "c2".ljust(32, "0")
    v_table, v_fv, v_rec = "e1".ljust(32, "0"), "e2".ljust(32, "0"), "e3".ljust(32, "0")
    pdi.tables["sys_atf_test"] = [
        {"sys_id": test, "name": "T", "sys_updated_on": "2026-01-01 10:00:00"}
    ]
    pdi.tables["sys_atf_step_config"] = [
        {"sys_id": cfg_ins, "name": "Record Insert"},
        {"sys_id": cfg_val, "name": "Record Validation"},
    ]
    pdi.tables["atf_input_variable"] = [
        {"sys_id": v_table, "element": "table"},
        {"sys_id": v_fv, "element": "field_values"},
        {"sys_id": v_rec, "element": "record_id"},
    ]
    t = "2026-01-01 10:00:01"
    pdi.tables["sys_atf_step"] = [
        {
            "sys_id": ins,
            "test": test,
            "active": "true",
            "step_config": cfg_ins,
            "order": "1",
            "sys_updated_on": t,
        },
        {
            "sys_id": val,
            "test": test,
            "active": "true",
            "step_config": cfg_val,
            "order": "2",
            "sys_updated_on": t,
        },
    ]
    ref = f"{{{{step['{ins}'].record_id}}}}"

    def value(step: str, var: str, v: str) -> dict[str, Any]:
        return {
            "sys_id": f"{step[:8]}{var[:2]}".ljust(32, "9"),
            "document": "sys_atf_step",
            "document_key": step,
            "variable": var,
            "value": v,
            "sys_updated_on": t,
        }

    pdi.tables["sys_variable_value"] = [
        value(ins, v_table, "incident"),
        value(ins, v_fv, "short_description=x^impact=2^urgency=2^EQ"),
        value(val, v_table, "incident"),
        value(val, v_fv, "priority=3^EQ"),
        value(val, v_rec, ""),  # the reference lives in the data pill row
    ]
    pdi.tables["sys_element_mapping"] = [
        {"sys_id": "m" * 32, "id": val, "field": "record_id", "value": ref}
    ]
    return pdi, test, [ins, val]


def _atf_steps_check(**kw: Any) -> Any:
    return check(
        id="s",
        type="atf_steps",
        test="name=T",
        steps=[
            {
                "config": "Record Insert",
                "inputs": {"table": "incident", "field_values": "impact=2^urgency=2"},
            },
            {
                "config": "Record Validation",
                "inputs": {"record_id": "step:1", "field_values": "priority=3"},
            },
        ],
        **kw,
    )


def test_atf_steps() -> None:
    pdi, _, _ = _atf_pdi()
    ctx = RunContext(tag="t")
    res = evaluate(_atf_steps_check(), pdi, ctx)  # type: ignore[arg-type]
    assert res.passed, res.detail
    # a wrong expected value fails, naming the missing term
    pdi.tables["sys_variable_value"][3]["value"] = "priority=4^EQ"
    res = evaluate(_atf_steps_check(), pdi, ctx)  # type: ignore[arg-type]
    assert not res.passed and "priority=3" in res.detail
    assert evaluate(_atf_steps_check(configs_only=True), pdi, ctx).passed  # type: ignore[arg-type]
    # a validation that doesn't read the inserted record fails
    pdi.tables["sys_variable_value"][3]["value"] = "priority=3^EQ"
    pdi.tables["sys_element_mapping"][0]["value"] = ""
    res = evaluate(_atf_steps_check(), pdi, ctx)  # type: ignore[arg-type]
    assert not res.passed and "record_id" in res.detail
    # an inactive step doesn't count; the order must match
    pdi.tables["sys_atf_step"][1]["active"] = "false"
    res = evaluate(_atf_steps_check(configs_only=True), pdi, ctx)  # type: ignore[arg-type]
    assert not res.passed and "want" in res.detail


def test_atf_steps_bad_step_reference_is_unevaluable() -> None:
    pdi, _, _ = _atf_pdi()
    c = check(
        id="s",
        type="atf_steps",
        test="name=T",
        steps=[
            {"config": "Record Insert"},
            {"config": "Record Validation", "inputs": {"record_id": "step:3"}},
        ],
    )
    res = evaluate(c, pdi, RunContext(tag="t"))  # type: ignore[arg-type]
    assert not res.passed and "could not evaluate" in res.detail


def test_atf_test_passed() -> None:
    pdi, test, _ = _atf_pdi()
    ctx = RunContext(tag="t")
    c = check(id="p", type="atf_test_passed", test="name=T")
    assert "never run" in evaluate(c, pdi, ctx).detail  # type: ignore[arg-type]
    pdi.tables["sys_atf_test_result"] = [
        {
            "sys_id": "r" * 32,
            "test": test,
            "status": "success",
            "sys_created_on": "2026-01-01 10:00:05",
        }
    ]
    assert evaluate(c, pdi, ctx).passed  # type: ignore[arg-type]
    # changed after the run: a stale pass doesn't count
    pdi.tables["sys_variable_value"][1]["sys_updated_on"] = "2026-01-01 10:00:09"
    assert "changed after" in evaluate(c, pdi, ctx).detail  # type: ignore[arg-type]
    pdi.tables["sys_variable_value"][1]["sys_updated_on"] = "2026-01-01 10:00:01"
    pdi.tables["sys_atf_test_result"][0]["status"] = "failure"
    assert "failure" in evaluate(c, pdi, ctx).detail  # type: ignore[arg-type]


def test_atf_steps_wildcard_and_named_output() -> None:
    pdi, _, (ins, _val) = _atf_pdi()
    pdi.tables["sys_variable_value"][3]["value"] = f"opened_by={{{{step['{ins}'].user}}}}^EQ"
    ctx = RunContext(tag="t")

    def c(fv: str) -> Any:
        return check(
            id="s",
            type="atf_steps",
            test="name=T",
            steps=[
                {"config": "Record Insert"},
                {"config": "Record Validation", "inputs": {"field_values": fv}},
            ],
        )

    assert evaluate(c("opened_by=step:1.user"), pdi, ctx).passed  # type: ignore[arg-type]
    assert evaluate(c("opened_by=*"), pdi, ctx).passed  # type: ignore[arg-type]
    assert not evaluate(c("opened_by=step:1"), pdi, ctx).passed  # type: ignore[arg-type]
    assert not evaluate(c("caller_id=*"), pdi, ctx).passed  # type: ignore[arg-type]
