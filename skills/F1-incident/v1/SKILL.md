---
name: incident-investigation
description: Investigate a new ServiceNow incident. Set its CI, find related changes, duplicate open incidents, open problems and published knowledge articles, link or attach them, and add a work note. Use when a task asks you to investigate a just-logged incident.
---

## When to use it
Investigating one new incident: link related records and add a work note.

## Tool-call order
1. `incident_get({"id": "<incident number>"})`. Note symptom, system, start time, `record.sys_id`.
2. CI: `table_query({"table": "cmdb_ci", "query": "nameLIKE<word>", "fields": ["sys_id", "name"]})` or `cmdb_ci_search({"className": "cmdb_ci", "query": "nameLIKE<a>^ORnameLIKE<b>"})`.
3. Incidents:
   - `incident_search({"text": "<word>"})`
   - `incident_search({"query": "cmdb_ci=<ci sys_id>^ORdescriptionLIKE<phrase>", "fields": ["number", "sys_id", "short_description", "state", "opened_at"]})`
4. CI-linked records: `table_query({"table": "task_ci", "query": "ci_item=<ci sys_id>", "fields": ["task", "task.short_description"]})`.
5. Changes: `change_search({"query": "cmdb_ci=<ci sys_id>", "fields": ["number", "short_description", "description"]})`.
6. Problems: `problem_search({"query": "cmdb_ci=<ci sys_id>"})`.
7. Articles (try several keywords): `kb_search({"text": "<word>", "fields": ["number", "short_description", "workflow_state", "sys_id"]})`. Fallback: `table_query` on `kb_knowledge` with `textLIKE<word>`.
8. Write:
   1. `incident_update({"id": "<incident number>", "cmdbCi": "<ci sys_id>", "extraFields": {"parent_incident": "<parent sys_id>"}})`. Omit `extraFields` if no parent.
   2. `problem_link_incident({"problemId": "<problem number>", "incidentIds": ["<incident number>"]})`.
   3. New problem: `problem_create({"shortDescription": "<text>", "description": "<text>", "cmdbCi": "<ci sys_id>"})`, then link all its incidents.
   4. Per related article: `table_create({"table": "m2m_kb_task", "fields": {"kb_knowledge": "<kb sys_id>", "task": "<incident sys_id>"}})`.
   5. `incident_add_note({"id": "<incident number>", "kind": "work_note", "text": "<note>"})`.

## Required fields and their valid values
- sys_id: `cmdbCi`, `cmdb_ci=`, `parent_incident`, `m2m_kb_task` fields. Numbers: `problem_link_incident`.
- Query syntax: `LIKE`, `^` (AND), `^OR` (OR). `kind` is `"work_note"`.

Related means:
- **Change**: this CI, implemented just before the symptom started.
- **Parent incident**: earliest open incident with the same symptom; tie → lowest number. Same CI, different symptom doesn't count.
- **Problem**: open, this symptom, this CI. If one exists, link only this incident.
- **Knowledge article**: published, title covers this issue.

## Common errors and how to recover
- `SN_API_UNAVAILABLE` from `kb_search` is normal; read the returned records.
- Search finds only this incident: retry with `cmdb_ci=` or task_ci.
- Change in state New but description says implemented: related; note the mismatch.
- Empty article body: don't claim what it says.
- `problem_id` stays empty after linking: expected, don't retry.

## Final checklist
- [ ] CI set.
- [ ] Parent set and problem linked/created only per policy.
- [ ] Only related articles attached.
- [ ] Note has CI, change and article numbers, parent and problem (or "none"), likely cause, next step.
- [ ] No false claims; no customer comment.
