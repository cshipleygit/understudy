---
name: catalog-item-build
description: Build a new ServiceNow catalog item with ordered variables in a given catalog and category, recorded in a new update set rather than Default. Uses catalog_item_build (dry run, then real build) and checks the result with catalog_item_export. Use it when a task asks for a new catalog item or request form built to a spec.
---

## When to use it
Use it when the task asks for a new catalog item (name, catalog, category, ordered variables) recorded in its own update set.

## Tool-call order
1. Check the current state. These calls can run in parallel:
   - `update_set_current_get({})`. If `effective.isDefault` is true, create a new update set.
   - `catalog_search({"text": "<item name>"})`. Expect 0 results.
   - `table_query({"table": "sc_category", "query": "title=<category>", "fields": ["sys_id","title","sc_catalog","active"]})`. `sc_catalog.display` must be the spec's catalog.
2. Create the update set: `update_set_create({"name": "<item name> catalog item", "description": "<short purpose>"})`. Keep `updateSet.sysId`.
3. Make it current: `update_set_set_current({"id": "<update set sysId>"})`.
4. Dry run: call `catalog_item_build` with the payload plus `"dryRun": true`.
   - `category create: 1` only links the item to the existing category. This is fine.
   - Every `remove` and `update` count must be 0.
5. Real build: repeat the same call without `dryRun`. Keep the new item id.
6. Verify:
   - `catalog_item_export({"id": "<item sys_id>"})`.
   - Repeat the `sc_category` query. It must still return 1 record.

Payload:
```
{"item": {"name": "<item name>", "catalogs": ["<catalog>"], "categories": ["<category>"]},
 "variables": [
  {"name": "<var>", "question": "<text>", "type": "Select Box", "mandatory": true,
   "choices": [{"label": "<Label>", "value": "<value>", "order": 100}]},
  {"name": "<var>", "question": "<text>", "type": "Reference", "reference": {"table": "<table>"}, "mandatory": false}],
 "updateSetId": "<update set sysId>"}
```

## Required fields and their valid values
- `type` values:
  - `Single Line Text`
  - `Multi Line Text`
  - `Select Box`
  - `Date`
  - `CheckBox`
  - `Yes / No`
  - `Reference` (a user reference uses table `sys_user`)
- `mandatory`: `true` only if the spec marks the variable mandatory. Otherwise `false`.
- Copy names, questions, choice labels and values exactly, in the spec's order.
- Choice `order`: 100, 200, 300 and so on.
- Catalog and category: give the title or the sys_id. Use the sys_id if a title is ambiguous.

## Common errors and how to recover
- Default is current: do steps 2–3 before any build.
- Item already exists: do not build a duplicate. Report it.
- Category not found: retry with `titleLIKE<word>`. Never create a category.
- Dry run shows a remove or an update: fix the payload, then dry-run again.
- Export differs from the spec: rebuild with the corrected payload and the same `updateSetId`.
- Export leaves out `mandatory` on optional variables: this is normal.

## Final checklist
- [ ] A new update set is current and was passed to both build calls.
- [ ] There is exactly one item, in the right catalog and existing category.
- [ ] The export matches the spec's variable order, types, mandatory flags and choices.
- [ ] No other item or variable set was changed.
- [ ] The reply gives:
  - the item and update set sys_ids;
  - the catalog and category;
  - each variable's details;
  - that you verified by export.
