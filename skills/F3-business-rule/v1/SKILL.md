---
name: business-rule-build
description: Build one ServiceNow business rule (sys_script) from a spec. Records it in its own new update set (never Default), checks stored choice values, creates the rule, reads it back and reports. Use when a task asks to build a business rule under a platform-team policy.
---

## When to use it
- The task asks for a new business rule with a name, table, timing, order and behaviour.
- Not for changing existing rules or records.

## Tool-call order
1. `update_set_current_get({})`. If it shows Default or `"none_chosen"`, create a new set (step 4).
2. `dev_artifact_list({"type": "business_rule", "text": "<rule name>", "fields": ["name", "collection", "active", "sys_id"]})`. Expect `count: 0`.
3. For each choice field the rule tests or sets, get stored values. Urgency, impact and priority choices are on `task`:
   `table_query({"table": "sys_choice", "query": "nameINtask,<table>^element=<field>", "fields": ["name", "element", "value", "label", "inactive"]})`
   Use `value` (e.g. `2`), not `label`.
4. `update_set_create({"name": "<rule name>", "description": "<summary>"})`. Keep `updateSet.sysId`.
5. `update_set_set_current({"id": "<update set sysId>"})`. Check `"changed": true`.
6. `dev_artifact_create({"type": "business_rule", "fields": {...}})`. Check `"updateSetCheck": "landed"`. Keep the rule `sysId`.
7. `dev_artifact_get({"type": "business_rule", "id": "<rule sysId>"})`. Compare every field to the spec.
8. Optional: `table_query({"table": "sys_update_xml", "query": "update_set=<update set sysId>", "fields": ["name", "type", "target_name", "action"]})`. Expect only the rule.

## Required fields and their valid values
- `name`: exact rule name.
- `collection`: table, e.g. `"incident"`.
- `when`: `"before"` (before save), `"after"` or `"async"`.
- `action_insert`, `action_update`: `true`/`false` per spec. Created = insert; updates = update.
- `action_delete`, `action_query`: `false`.
- `order`: integer as given.
- `active`, `advanced`: `true`.
- `filter_condition` (optional): `"<field>=<stored value>^EQ"`.
- `description`: short summary.
- `script`, also checking the condition:
```
(function executeRule(current, previous /*null when async*/) {
	if (current.getValue('<field>') != '<stored value>')
		return;
	current.setValue('<target field>', '<stored value>');
	current.work_notes = '<note text exactly as given>';
})(current, previous);
```
- Empty test: `current.<field>.nil()`. Copy: `current.<field> = current.<other field>;`.
- Never call `current.update()` in a before rule.
- Copy note text exactly, including the final period.

## Common errors and how to recover
- Choice query empty: retry with `nameINtask,<table>^element=<field>`. Don't `^OR` several elements in one query.
- Rule name already exists: don't create a second; report it.
- `updateSetCheck` not `"landed"`, or set is Default: redo step 5, then check `sys_update_xml`.
- Read-back differs from spec: fix that rule; don't create another.
- No note text given: don't invent one; say so.
- Don't create test records or touch other rules.

## Final checklist
- [ ] New update set, current, not Default.
- [ ] One rule, exact name, active; read-back matches spec.
- [ ] `updateSetCheck` is `"landed"`.
- [ ] Final message gives:
  - update set name and sys_id, made current (was Default);
  - rule name, sys_id, table, timing, actions, order;
  - condition value, what it sets, exact note text;
  - other cases untouched, no prior duplicate;
  - read back but not live-tested.
