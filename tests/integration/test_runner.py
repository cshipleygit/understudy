"""run_task end to end: real loop + mock MCP server, fake PDI with created-by/when."""

import functools
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import anyio
import pytest

from tests.unit.test_loop import ScriptedAdapter, turn
from understudy.ledger import Ledger
from understudy.models.base import ToolCall
from understudy.pdi.cleanup import STAMP
from understudy.pdi.client import PdiError
from understudy.runner import (
    CollateralChange,
    LeakError,
    RunSetup,
    Skill,
    check_skill_for_leaks,
    run_task,
)
from understudy.tasks.schema import Task
from understudy.tools.mcp_client import mock_server
from understudy.trace import Redactor

USER = "eval.user"
CLEAN_POINT = "2000-01-01 00:00:00"
CHILDREN = {"task": ("incident", "problem", "change_request"), "cmdb_ci": ("cmdb_ci_appl",)}


class WindowPdi:
    """Fake PDI that stamps sys_created_by/sys_created_on and understands `>=` on dates."""

    user = USER

    def __init__(self, fail_create: bool = False) -> None:
        self.tables: dict[str, list[dict[str, Any]]] = {}
        self.fail_create = fail_create
        self._n = 0

    def _match(self, row: dict[str, Any], query: str) -> bool:
        for part in filter(None, query.split("^")):
            if ">=" in part:
                k, v = part.split(">=", 1)
                if str(row.get(k, "")) < v:
                    return False
            elif "<" in part:
                k, v = part.split("<", 1)
                if not str(row.get(k, "")) < v:
                    return False
            else:
                k, _, v = part.partition("=")
                if str(row.get(k, "")) != v:
                    return False
        return True

    def _rows(self, table: str) -> list[dict[str, Any]]:
        """Rows of the table and, like ServiceNow, of every table that extends it."""
        out = list(self.tables.get(table, []))
        for child in CHILDREN.get(table, ()):
            out.extend(self.tables.get(child, []))
        return out

    def query(self, table: str, query: str = "", **_: Any) -> list[dict[str, Any]]:
        return [r for r in self._rows(table) if self._match(r, query)]

    def count(self, table: str, query: str = "") -> int:
        return len(self.query(table, query))

    def get(self, table: str, sys_id: str, **_: Any) -> dict[str, Any]:
        return next(r for r in self._rows(table) if r["sys_id"] == sys_id)

    def create(self, table: str, values: dict[str, Any]) -> dict[str, Any]:
        if self.fail_create:
            raise PdiError(403, "ACL")
        self._n += 1
        row = {
            "sys_id": f"{self._n:032x}",
            "sys_created_by": USER,
            "sys_created_on": datetime.now(UTC).strftime(STAMP),
            **values,
        }
        self.tables.setdefault(table, []).append(row)
        return row

    def update(self, table: str, sys_id: str, values: dict[str, Any]) -> dict[str, Any]:
        row = self.get(table, sys_id)
        row.update(values)
        return row

    def delete(self, table: str, sys_id: str) -> None:
        for name in (table, *CHILDREN.get(table, ())):
            if name in self.tables:
                self.tables[name] = [r for r in self.tables[name] if r["sys_id"] != sys_id]


TASK = Task.model_validate(
    {
        "id": "F1-T01",
        "family": "F1-incident",
        "split": "train",
        "prompt": "Look at incident {fixtures.inc.number} and tell me what it is about.",
        "fixtures": [
            {
                "name": "inc",
                "table": "incident",
                "values": {"number": "INC0000042", "short_description": "Email crashes"},
            },
        ],
        "checks": [
            {
                "id": "fixture_seen",
                "type": "record_exists",
                "table": "incident",
                "query": "sys_id={fixtures.inc.sys_id}",
            },
        ],
    }
)


def run(
    tmp_path: Path, pdi: WindowPdi, adapter: ScriptedAdapter, task: Task = TASK
) -> dict[str, Any]:
    setup = RunSetup(
        run_id=f"20261125-000000-{task.id}-test-C0-abcd",
        task=task,
        model="scripted",
        role="student",
        condition="C0",
        skill=None,
        server=mock_server(),
        trace_dir=tmp_path,
        redactor=Redactor([]),
        clean_point_utc=CLEAN_POINT,
        allow=["incident_get", "group_search"],
    )
    anyio.run(
        functools.partial(
            run_task,
            setup,
            adapter=adapter,
            pdi=cast(Any, pdi),
            ledger=Ledger(tmp_path / "l.jsonl"),
        )
    )
    return json.loads((tmp_path / f"{setup.run_id}.meta.json").read_text())


def test_full_run_creates_fixtures_grades_and_cleans_up(tmp_path: Path) -> None:
    pdi = WindowPdi()
    adapter = ScriptedAdapter(
        [
            turn(calls=[ToolCall("c1", "incident_get", {"number": "INC0000042"})]),
            turn(text="Email."),
        ]
    )
    meta = run(tmp_path, pdi, adapter)
    assert meta["status"] == "completed"
    assert meta["grade"]["success"] is True
    assert meta["context"]["fixtures"]["inc"]["number"] == "INC0000042"
    assert meta["totals"]["cleaned"] == 1 and meta["totals"]["residue_after"] == 0
    assert pdi.tables["incident"] == []  # the fixture is gone
    assert adapter.begun_with is not None
    assert "INC0000042" in adapter.begun_with[2]  # the prompt placeholder was filled
    assert adapter.begun_with[1] == ["incident_get", "group_search"]


def test_dirty_pdi_refuses_to_start(tmp_path: Path) -> None:
    pdi = WindowPdi()
    pdi.create("incident", {"short_description": "left over"})
    meta = run(tmp_path, pdi, ScriptedAdapter([]))
    assert meta["status"] == "harness_error"
    assert "dirty PDI" in meta["status_detail"]
    assert len(pdi.tables["incident"]) == 1  # nothing touched


def test_fixture_failure_is_a_harness_error_and_still_cleans(tmp_path: Path) -> None:
    meta = run(tmp_path, WindowPdi(fail_create=True), ScriptedAdapter([]))
    assert meta["status"] == "harness_error"
    assert meta["status_detail"].startswith("fixtures:")
    assert meta["totals"]["residue_after"] == 0


def test_leaky_skill_is_refused_for_test_tasks() -> None:
    test_task = TASK.model_copy(
        update={"id": "F1-T05", "split": "test", "answer_key": {"group": "Zephyr Payroll"}}
    )
    with pytest.raises(LeakError):
        check_skill_for_leaks(
            Skill("Route payroll issues to Zephyr Payroll.", "v1"), [TASK, test_task]
        )


def test_a_crash_still_leaves_a_harness_error_record(tmp_path: Path) -> None:
    class Boom(ScriptedAdapter):
        def begin(self, *args: Any, **kwargs: Any) -> None:
            raise RuntimeError("adapter exploded")

    pdi = WindowPdi()
    with pytest.raises(BaseException):  # noqa: B017 - anyio may wrap it in a group
        run(tmp_path, pdi, Boom([]))
    (meta_path,) = tmp_path.glob("*.meta.json")
    meta = json.loads(meta_path.read_text())
    assert meta["status"] == "harness_error" and "crashed" in meta["status_detail"]
    assert meta["totals"]["residue_after"] == 0 and pdi.tables["incident"] == []


def test_public_vocabulary_is_not_a_leak() -> None:
    test_task = TASK.model_copy(
        update={"id": "F1-T05", "split": "test", "answer_key": {"category": "software"}}
    )
    skill = Skill("Set the category to software when an application fails.", "v1")
    with pytest.raises(LeakError):
        check_skill_for_leaks(skill, [TASK, test_task])
    check_skill_for_leaks(skill, [TASK, test_task], frozenset({"software"}))


def test_changing_a_record_that_existed_before_the_run_stops_the_batch(tmp_path: Path) -> None:
    f3 = Task.model_validate(
        {
            "id": "F3-T01",
            "family": "F3-business-rule",
            "split": "train",
            "prompt": "Create the business rule described below, please.",
            "checks": [{"id": "x", "type": "record_exists", "table": "sys_script", "query": ""}],
        }
    )
    pdi = WindowPdi()
    demo = {
        "sys_id": "d" * 32,
        "sys_created_by": "admin",
        "sys_created_on": "2020-01-01 00:00:00",
        "sys_updated_by": USER,
        "sys_updated_on": "2999-01-01 00:00:00",  # changed inside the run's window
        "name": "Out-of-box rule",
    }
    pdi.tables["sys_script"] = [demo]
    with pytest.raises(CollateralChange):
        run(tmp_path, pdi, ScriptedAdapter([turn(text="Done.")]), f3)
    (meta_path,) = tmp_path.glob("*.meta.json")
    meta = json.loads(meta_path.read_text())
    assert meta["status"] == "completed"  # the result stands
    assert meta["totals"]["collateral"] == [{"table": "sys_script", "sys_id": "d" * 32}]
    assert pdi.tables["sys_script"] == [demo]  # never deleted by cleanup


def test_other_families_skip_the_collateral_scan(tmp_path: Path) -> None:
    meta = run(tmp_path, WindowPdi(), ScriptedAdapter([turn(text="Email.")]))
    assert meta["totals"]["collateral"] == []
