---
name: atf-test-build
description: Build, run and verify one ServiceNow ATF test made of server-side record steps (Record Insert, Record Update, Record Validation). Work goes in a new update set, and the test runs in a new suite. Use when a task asks for an ATF or regression test that creates or updates a record and checks field values.
---

## When to use it
- Use for a new ATF test that inserts or updates a record and then checks field values.
- Never edit existing tests, steps or suites.

## Tool-call order
1. `atf_environment_check({})`, `update_set_current_get({})`, `atf_test_list({"text": "<test name>"})` (expect `count: 0`).
2. `update_set_create({"name": "ATF - <test name>", "description": "<...>"})`, then `update_set_set_current({"id": "<set sysId>"})`.
3. `atf_step_config_get({"id": "Record Insert"})`, then the same for `"Record Update"` and `"Record Validation"`.
4. Create the test with only the insert step. Keep the test `sysId` and `steps[0].sysId` (the insert step id):
   `atf_test_create({"name": "<exact name>", "description": "<...>", "active": true, "steps": [{"stepConfig": "Record Insert", "description": "<...>", "inputs": {"table": "<table>", "field_values": {"short_description": "ATF test", "<field>": "<value>"}, "assert_type": "record_successfully_inserted"}}]})`
5. Add each remaining step in order: `atf_step_add({"testId": "<test sysId>", "stepConfig": "<config>", "description": "<...>", "inputs": {...}})`
6. `atf_test_get({"id": "<test sysId>"})` to check that the test is active and the steps are in order.
7. `atf_suite_create({"name": "<test name> - Suite", "description": "<...>", "testIds": ["<test sysId>"]})`
8. `atf_suite_run({"suiteId": "<suite sysId>"})`
9. Poll `atf_run_status({"progressId": "<id>"})` until `done` is true.
10. `atf_run_results({"resultId": "<id>", "failedOnly": false, "includeSteps": true})`

## Required fields and their valid values
- Use only `Server - Independent` step configs. Do not use UI or script steps.

  | Step | `field_values` | `assert_type` |
  |---|---|---|
  | Record Insert | JSON object | `record_successfully_inserted` |
  | Record Update | JSON object | `record_successfully_updated` |
  | Record Validation | encoded query, e.g. `<f1>=<v1>^<f2>=<v2>` | `record_validated` |

- Update and Validation steps also need `"table": "<table>"` and `"record_id": "{{step['<insert step sysId>'].record_id}}"`.
- Use stored values, not labels. For example, "2 - Medium" is `"2"`.

## Common errors and how to recover
- If the current set is still Default, set your set current again or pass `"updateSetId"` to `atf_test_create` and `atf_suite_create`.
- If the test already exists, report it. Do not modify or duplicate it.
- Never guess a step sysId. Use the id returned by `atf_test_create`.
- If a run fails, call `atf_run_results` with `"failedOnly": true` and read each step `output`. Fix only your test (labels used instead of values, wrong `record_id`, wrong table, wrong `field_values` format), then rerun the suite.
- If the instance really behaves differently from what the task expects, report the actual behavior. Never weaken assertions.
- If a step config is not found, use `atf_step_config_list({"environment": "Server - Independent", "text": "<word>"})`.

## Final checklist
- [ ] A new non-Default update set is current, and every create returned `updateSetCheck: landed`.
- [ ] There is one active test with the exact name, and its server-side steps are in order.
- [ ] The suite run shows failure 0 and error 0.
- [ ] The final message lists the update set, test and suite (each with name and sys_id), every step, the run outcome, and any fixes.
