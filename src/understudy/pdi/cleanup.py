"""Residue scan and cleanup by run window (SPEC §5.4).

Everything a run creates is found by who created it (the integration user) and when
(at or after the clean point), on the family's table list only. Cleanup deletes those
records; the residue scan must then find none. Never run rec2skill or a manual
switchboard session against the PDI at the same time (SPEC §12.2).
"""

from __future__ import annotations

import json
import sys
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from understudy.pdi.client import PdiClient, PdiError

# Tables a run may create records in, per family (SPEC §4). Order matters for deletes:
# children first. Final lists are settled at each family's milestone.
FAMILY_TABLES: dict[str, tuple[str, ...]] = {
    # Deleting a task removes its task_ci and task_sla rows (they can't be deleted directly
    # by the integration user); they stay listed so the residue scan checks them.
    "F1-incident": (
        "sys_journal_field",
        "m2m_kb_task",
        "task",
        "cmdb_rel_ci",
        "cmdb_ci",
        "task_ci",
        "task_sla",
    ),
    # Confirmed by scripts/probe_f2_catalog.py (M10). The update-set preferences go first, so
    # the user's current set falls back to Default. Deleting metadata writes new
    # sys_update_xml rows and sys_metadata_delete tombstones, which a later pass removes.
    # sys_update_version (version history) can't be deleted by the integration user (403)
    # and isn't listed: it holds history only, and nothing reads it.
    "F2-catalog": (
        "sys_user_preference",
        "question_choice",
        "io_set_item",
        "item_option_new",
        # Base "Item Option" rows: a generic `table_create` can write them (A5 left 3, M16).
        "sc_cat_item_option",
        "sc_cat_item_category",
        "sc_cat_item_catalog",
        "sc_cat_item",
        "item_option_new_set",
        "sys_update_xml",
        "sys_metadata_delete",
        "sys_update_set",
    ),
    # Confirmed by scripts/probe_f3_rules.py (M11). Rules go right after the preferences, so
    # no rule a run wrote fires on the deletes that follow. The grader's test records are
    # tasks; deleting one removes its journal rows (and task_ci/task_sla, as in F1). Deleting
    # a rule writes a DELETE update-xml row and a tombstone (no `system` rows).
    "F3-business-rule": (
        "sys_user_preference",
        "sys_script",
        "sys_journal_field",
        "task",
        "task_ci",
        "task_sla",
        "sys_update_xml",
        "sys_metadata_delete",
        "sys_update_set",
    ),
    # Confirmed by scripts/probe_f4_atf.py (M12). Steps go before their value rows: deleting
    # a step removes its `sys_variable_value` rows, which the integration user can't delete
    # itself (403). Data-pill rows (`sys_element_mapping`) stay behind and are deleted here.
    # A suite run (CI/CD API) writes results, execution trackers and a "CICD adhoc schedule"
    # (`sys_atf_schedule`). Its rollback contexts ("Test Execution", already rolled back) are
    # platform history, like `sys_update_version`, and aren't listed. No `system` rows.
    "F4-atf": (
        "sys_user_preference",
        "sys_atf_test_suite_test",
        "sys_atf_test_suite",
        "sys_atf_step",
        "sys_element_mapping",
        "sys_variable_value",
        "sys_atf_test",
        "sys_atf_test_result_step",
        "sys_atf_test_result_item",
        "sys_atf_test_result",
        "sys_atf_test_suite_result",
        "sys_atf_schedule",
        "sys_execution_tracker",
        "sys_update_xml",
        "sys_metadata_delete",
        "sys_update_set",
    ),
}

# Tables where a run must not change a record that existed before it: cleanup can't undo
# that. F3: a model can edit an out-of-box rule with `dev_artifact_update`, and a rule it
# wrote can change other records when the grader's insert fires it.
COLLATERAL_TABLES: dict[str, tuple[str, ...]] = {
    "F3-business-rule": ("sys_script", "task"),
    # F4: a model can change one of the PDI's 171 demo tests, its steps or its suites.
    "F4-atf": ("sys_atf_test", "sys_atf_step", "sys_atf_test_suite"),
}

STAMP = "%Y-%m-%d %H:%M:%S"  # ServiceNow's raw (UTC) date-time format


@dataclass(frozen=True)
class Residue:
    table: str
    sys_id: str
    label: str


def now_utc() -> str:
    return datetime.now(UTC).strftime(STAMP)


def window_query(user: str, since_utc: str) -> str:
    """Records the integration user created at or after `since_utc` (raw UTC value).

    Whether the PDI compares a literal date-time in UTC is checked read-only at M4
    (PLAN.md platform facts) before cleanup deletes anything on a real run.
    """
    return f"sys_created_by={user}^sys_created_on>={since_utc}"


class CleanPoint:
    """The time after which every record the integration user creates belongs to us."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def read(self) -> str | None:
        if not self.path.exists():
            return None
        return str(json.loads(self.path.read_text(encoding="utf-8"))["since_utc"])

    def set(self, since_utc: str) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"since_utc": since_utc}), encoding="utf-8")


def scan(client: PdiClient, tables: tuple[str, ...], since_utc: str) -> list[Residue]:
    found: list[Residue] = []
    query = window_query(client.user, since_utc)
    for table in tables:
        rows = client.query(table, query, fields=["sys_id", "sys_created_on"], limit=1000)
        found.extend(Residue(table, r["sys_id"], r.get("sys_created_on", "")) for r in rows)
    return found


def collateral(client: PdiClient, tables: tuple[str, ...], since_utc: str) -> list[Residue]:
    """Records the integration user changed at or after `since_utc` that existed before it."""
    query = f"sys_updated_by={client.user}^sys_updated_on>={since_utc}^sys_created_on<{since_utc}"
    found: list[Residue] = []
    for table in tables:
        rows = client.query(table, query, fields=["sys_id", "sys_updated_on"], limit=100)
        found.extend(Residue(table, r["sys_id"], r.get("sys_updated_on", "")) for r in rows)
    return found


def _empty_update_set(client: PdiClient, set_sys_id: str) -> None:
    """Delete every row in a run's update set, whoever wrote it. A platform rule can write a
    row as `system` (seen on the PDI, M10); the creator scan misses it, and a set that still
    has rows can't be deleted (403)."""
    for row in client.query(
        "sys_update_xml", f"update_set={set_sys_id}", fields=["sys_id"], limit=1000
    ):
        try:
            client.delete("sys_update_xml", row["sys_id"])
        except PdiError as exc:
            if exc.status != 404:
                raise


# Deleting a record of these tables makes the platform write a DELETE row as `system` (in
# the then-current update set, Default after cleanup). Seen on the PDI for catalog items
# only (M10); the creator scan can't find it, so it's removed by name.
SYSTEM_DELETE_ROWS = frozenset({"sc_cat_item"})


def _delete_system_rows(client: PdiClient, table: str, sys_id: str) -> None:
    for row in client.query(
        "sys_update_xml", f"name={table}_{sys_id}^sys_created_by=system", fields=["sys_id"]
    ):
        try:
            client.delete("sys_update_xml", row["sys_id"])
        except PdiError as exc:
            if exc.status != 404:
                raise


def clean(
    client: PdiClient,
    tables: tuple[str, ...],
    since_utc: str,
    *,
    dry_run: bool = True,
    max_passes: int = 4,
    retry_wait_s: float = 10.0,
    patience_s: float = 60.0,
) -> list[Residue]:
    """Delete (or, by default, just list) what the integration user created since the point.

    Deleting can create records (a metadata delete writes an update-xml row and a
    tombstone), so deleting repeats until a scan finds nothing, at most `max_passes` times.

    A refused delete doesn't crash the cleanup (a crash there left a run with no record,
    M14): passes go on every `retry_wait_s` for up to `patience_s`, and whatever is still
    there at the end is residue, which the caller's scan finds (the run then ends as
    `harness_error`, with its record). The refusal seen in M14 was caused by a kept PDI
    session (see `PdiClient`), not by timing.
    """
    removed: list[Residue] = []
    started = time.monotonic()
    passes = 0
    first_refusal: float | None = None
    while True:
        found = scan(client, tables, since_utc)
        if dry_run:
            return found
        if not found:
            break
        passes += 1
        refused = 0
        for r in found:
            try:
                if r.table == "sys_update_set":
                    _empty_update_set(client, r.sys_id)
                client.delete(r.table, r.sys_id)
            except PdiError as exc:
                if exc.status != 404:  # already gone (a cascade from a parent delete) is fine
                    refused += 1
                    if first_refusal is None:
                        first_refusal = time.monotonic()
                        print(
                            f"cleanup: delete {r.table} {r.sys_id} refused ({exc.status}: "
                            f"{str(exc)[:300]}); "
                            f"retrying every {retry_wait_s:.0f} s for up to {patience_s:.0f} s",
                            file=sys.stderr,
                            flush=True,
                        )
                    continue
            if r.table in SYSTEM_DELETE_ROWS:
                _delete_system_rows(client, r.table, r.sys_id)
            removed.append(r)
        if not refused:
            if passes >= max_passes:
                break
            continue
        if time.monotonic() - started >= patience_s:
            print("cleanup: still refused; giving up (residue)", file=sys.stderr, flush=True)
            break
        time.sleep(retry_wait_s)
    if first_refusal is not None and not scan(client, tables, since_utc):
        waited = time.monotonic() - first_refusal
        print(f"cleanup: refused delete went through after {waited:.0f} s", file=sys.stderr)
    return removed
