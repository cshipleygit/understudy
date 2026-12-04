"""Per-family tool allow-lists and switchboard tiers (SPEC §3.3, §3.6, §4).

These are the draft lists from SPEC §4; each family's milestone finalises its list.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Family:
    key: str
    tiers: tuple[str, ...]
    tools: tuple[str, ...]


FAMILIES: dict[str, Family] = {
    f.key: f
    for f in (
        Family(
            "F1-incident",
            ("write",),
            (
                "incident_get",
                "incident_search",
                "incident_update",
                "incident_add_note",
                "problem_search",
                "problem_get",
                "problem_link_incident",
                "change_search",
                "change_get",
                "cmdb_ci_search",
                "cmdb_ci_get",
                "cmdb_ci_relations",
                "kb_search",
                "kb_article_get",
                "table_query",
                "table_schema",
                "record_lookup",
                "choice_list",
                "table_create",  # attach knowledge (m2m_kb_task); SPEC 1.4
                "problem_create",
            ),
        ),
        Family(
            "F2-catalog",
            ("write", "elevated"),
            (
                "catalog_item_build",
                "catalog_item_export",
                "catalog_item_get",
                "catalog_search",
                "choice_list",
                "table_query",
                "table_schema",
                "update_set_create",
                "update_set_set_current",
                "update_set_current_get",
            ),
        ),
        Family(
            "F3-business-rule",
            ("write", "elevated"),
            (
                "dev_artifact_create",
                "dev_artifact_get",
                "dev_artifact_list",
                "dev_artifact_update",
                "script_search",
                "table_schema",
                "table_query",
                "update_set_create",
                "update_set_set_current",
                "update_set_current_get",
            ),
        ),
        Family(
            "F4-atf",
            ("write", "atf"),
            (
                "atf_environment_check",
                "atf_step_config_list",
                "atf_step_config_get",
                "atf_test_list",
                "atf_test_get",
                "atf_test_create",
                "atf_test_update",
                "atf_step_add",
                "atf_step_update",
                "atf_step_reorder",
                "atf_suite_create",
                "atf_suite_add_tests",
                "atf_suite_run",
                "atf_run_status",
                "atf_run_results",
                # M12: ATF writes are refused in Default (DEFAULT_UPDATE_SET), so the model
                # must be able to make an update set, as in F2 and F3 (Decisions log).
                "update_set_create",
                "update_set_set_current",
                "update_set_current_get",
            ),
        ),
    )
}


def record_level(family: str) -> list[str]:
    """Ablation A5 (SPEC §9.4), F2 only: the family subset with the workflow tool
    `catalog_item_build` swapped for the record-level writes `table_create` and `table_update`."""
    if family != "F2-catalog":
        raise ValueError("the record-level tool set is defined for F2-catalog only")
    base = [t for t in FAMILIES[family].tools if t != "catalog_item_build"]
    return [*base, "table_create", "table_update"]


def subset(names: list[str], family: str) -> list[str]:
    """The family's tools that the server actually registered, in allow-list order."""
    available = set(names)
    return [t for t in FAMILIES[family].tools if t in available]


def missing(names: list[str], family: str) -> list[str]:
    """Allow-listed tools the server did not register (a setup error to report)."""
    available = set(names)
    return [t for t in FAMILIES[family].tools if t not in available]
