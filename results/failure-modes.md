# Failure analysis (M16)

**Scope.** All 248 failed headline test runs (306 student runs and 34 Opus ceiling runs, 17
held-out tasks; harness errors are not counted and are listed in `harness_errors.csv`).
Success is the exact checks plus, for F1, the LLM judge on the work note (judge-v4: 11/12 on
calibration, 6/6 on fresh held-out cases, owner labels blind). A first version of this file
used exact checks only (241 failures); the judge added 7, all in the seventh mode below.
Per-run tags: `failure_modes.csv`; rules: `scripts/tag_failures.py`; chart:
`failure-modes-{light,dark}.png`.

**Method.** Each failed run gets the first of seven modes that fits, by rules over its
status, its tool calls, its failed checks and its judge result. The rules were then checked by reading transcripts:
every gemma4:12b C1 run that ended without acting (24), the scripts of 18 F3 rules that
didn't behave, the tool errors behind every turn-limit run (grouped by message), and 3-4
runs from each other mode. Where reading changed a rule (an F2 update task whose new
variable had the wrong type was first tagged "never built"), the rule was fixed and all runs
re-tagged. A run can show several problems; only the first matching mode counts.

## Counts

| model, condition | failed | runtime error | turn limit | never acted | tried, never built | built, wrong behaviour | built, wrong details | work note failed judge |
|---|---|---|---|---|---|---|---|---|
| Opus 5.5, ceiling | 3 of 34 | 0 | 0 | 0 | 0 | 1 | 1 | 1 |
| gemma4 12B, no skill | 44 of 51 | 0 | 13 | 6 | 9 | 11 | 5 | 0 |
| gemma4 12B, skill | 38 of 51 | 0 | 2 | **24** | 1 | 2 | 5 | 4 |
| qwen3.5 9B, no skill | 46 of 51 | 1 | 19 | 2 | 1 | 13 | 10 | 0 |
| qwen3.5 9B, skill | 33 of 51 | 2 | 12 | 2 | 0 | 12 | 5 | 0 |
| qwen3.5 4B, no skill | 45 of 51 | 1 | 25 | 1 | 2 | 10 | 6 | 0 |
| qwen3.5 4B, skill | 39 of 51 | 6 | 17 | 0 | 0 | 11 | 3 | 2 |

By family: F1 fails mostly on the turn limit (37 of 69 failures); F2 on wrong details (20)
and never acting (13); F3 on wrong behaviour (52 of 70); F4 on the turn limit (41 of 59).
52 of the 248 failed runs end with an empty final answer (the model stops without a word),
24 of them gemma C1.

## Findings

### 1. gemma4:12b with the F2/F3 skill ends its first turn without acting

At headline, gemma C1 ended on turn 1, with thinking but no tool call and no text, in 11 of
12 F2 runs and 11 of 12 F3 runs. Its thinking lays out a correct plan ("... Let's start.")
and then the turn ends. This alone explains gemma's F2 result with the skill (0/12, against
2/12 without) and its F3 result (0/12 either way). It also happened in ablations A2 (16K),
A4 (thinking off) and A5 (record-level tools, 8 of 12 runs), all with the skill in the
system prompt. With the skill delivered by a `read_skill` tool instead (A3), the same model
made calls and succeeded on F2-T04 in 2 of 3 runs.

**Diagnostic replay** (`scripts/probe_gemma_empty_turn.py`; free, local; turn 1 only, no
tool executed, nothing counted): turn 1 of one recorded run per task, same model, system
prompt (rebuilt and checked against the run's hash), task prompt, tools, context and
thinking setting, seeds 1-3.

| system prompt | F2 + F3 tasks (8 tasks x 3 seeds) | F4 tasks, control (4 x 3) |
|---|---|---|
| skill as recorded | **2 of 24** turns make a call | 12 of 12 |
| same skill without its "Tool-call order" section | **24 of 24** | 12 of 12 |

A first single-seed sweep over every section of the F2 and F3 skills found the same: only
removing "Tool-call order" restored the call, and that section alone reproduced the empty
turn; removing the code fences (or changing them to `~~~`) didn't help. The replays
reproduce the recorded turns closely (same token counts at seed 1), so this is the model's
behaviour, not a lost tool call: the output tokens are all thinking. The F4 skill has a
"Tool-call order" section of the same style and doesn't trigger it, so the trigger is in
the content, not the heading; what exactly in it is not isolated.

**What this means.** A distilled skill can switch a particular model off entirely, and the
effect is model-specific (qwen3.5 with the same F2 skill went 4 to 6 of 12 for the 9B and
stayed 5 of 12 for the 4B). Only turn 1 was replayed: the table shows the call comes back
without that section, not that the runs would then succeed. Skill v1 stays the evaluated
skill (no revision from test results).

### 2. Turn limit: search loops in F1, argument-format retry loops in F4

- **F1 (37 runs).** Models searched for the configuration item by guessing CMDB class
  names. Across student runs: 41 "Invalid CMDB class" errors (`cmdb_ci_application`,
  `cmdb_ci_software`, ...), 21 `cmdb_ci_search` calls without the required `className`, and
  50 `cmdb_ci_get` "CI not found" errors from looking a sys_id up in the wrong class. The
  skill cut turn-limit endings on F1 from 28 of 45 runs to 10 (M9) and the 60-turn
  ablation (A6) showed the cap isn't what the skill fixes.
- **F4 (41 runs).** Retry loops on the ATF tools' argument formats: `field_values` must be
  an encoded-query string, not an object (39 errors); `record_id` must be a sys_id or a
  step-output reference (31); a reference to a step that isn't before the current one (9);
  `inputs` passed as a JSON string (8). The skill shows the right shapes but qwen still hit
  the limit in 15 of 24 C1 runs.

### 3. F3: the rule is created but doesn't do what was asked

52 of 70 F3 failures are a rule that exists but doesn't fire or block as the task asks.
From the scripts the models wrote:
- an encoded query (`category=Hardware`, `impact=1^descriptionISEMPTY`) put in the
  JavaScript `condition` field instead of `filter_condition` (gemma, no skill);
- an async rule that sets `work_notes` without saving (`current.update()`), so no note
  appears (F3-T04: all 6 qwen runs with the skill failed on this check alone);
- blocking a save with `throw new Error(...)` instead of `current.setAbortAction(true)`
  (F3-T06/T07);
- inverted or misspelled logic (`current.uergency`, returning when the value *did* change).

qwen3.5 4B with the skill failed all 12 F3 runs, 11 of them one behaviour check short
(partial 0.73-0.85). M11 predicted this before any test run: skill v1 teaches before-rules
with plain conditions and has no guidance on async saves or aborting.

### 4. Wrong details (35) and never built (17)

- **F2 wrong details (20):** variables in the wrong order, question texts reworded, a new
  variable created with the wrong type, a variable set attached twice.
- **F1 wrong details (15):** a related change not cited, a knowledge article not attached,
  the parent incident not set, a problem not created for three matching incidents. On
  F1-T07 three runs (two qwen3.5:9b without the skill and one Opus ceiling run) linked a demo
  problem that predates the task (PRB0000106, `F1-incident-test-notes.md`): the exact check counts that as wrong.
- **Never built (17, 9 of them gemma without the skill):** typically several failed table
  lookups, then an empty answer. One F2 error hint told the model to "check the table name
  with table_find", a tool not in the F2 subset.

### 5. Runtime errors (10 counted runs, 3 stops)

- 9 qwen runs ended on Ollama 500 errors while parsing the model's tool call ("XML syntax
  error ... element `<function>` closed by `</parameter>`" or "unexpected EOF"); 7 of the 9
  are qwen3.5:4b, 6 of those with the skill. They count as failures (`model_error`).
- 1 qwen3.5:9b run (F1, with skill) ended on an Ollama runner crash (M9 footnote).
- Not counted (harness errors, re-run): three CUDA out-of-memory stops during M15, and one
  `std::bad_alloc` model error in A3 (likely host RAM).

### 6. Work notes that only the judge failed (7)

Every exact check passed, but the note didn't meet the rubric. 4 are gemma with the skill:
bare record numbers with no explanation, a vague cause, "monitor" as the next step, and in
one note a duplicate incident left out. 2 are qwen3.5:4b with the skill: one lists an
unrelated, not-yet-implemented change under "related changes"; in the other the judge says
the problem link wasn't made, but the problem link is the incident's `parent` field, which
the exact check confirms: a judge misreading. 1 is Opus (F1-T07): the note says a related
incident was opened "1 minute earlier" when the gap was 1 second, and the rubric fails any
factual error. All 7 stand as graded (changing the rubric after seeing test results would tune
it to the test); the two borderline ones are named in the write-up.

### 7. The ceiling's three failures

- F1-T07 `...-a896`: linked the demo problem above (a confound in the task, not a model
  error).
- F1-T07 `...-6418`: the "1 minute earlier" note (section 6).
- F4-T05 `...-2461`: added a Record Query step after the refused insert; the check wants
  exactly Impersonate, Record Insert. The extra step only verifies; this check is probably
  stricter than the task text. Kept as graded.

## Proposals (not done; each needs the owner)

For understudy (a v2 or a SPEC change; v1 results stay as they are):
1. **Skill smoke test per student:** replay turn 1 on train tasks with the skill before any
   test run (the probe above; free) and flag a model that doesn't act.
2. The F2 skill names `catalog_item_build`, which ablation A5's record-level arm doesn't
   offer: a record-level skill is needed before A5's C1 arm means anything.
3. Collateral scan (M14): compare a changed record with its previous `sys_update_version`
   before stopping a batch, so a re-save caused by cleanup doesn't stop it.
4. `understudy run` and the batch scripts: check counted cells before loading the model
   (skipping 180 cells took about 20 minutes).
5. F4-T05's `steps_in_order` check: allow extra read-only steps after the asserted ones in
   a future task version (not for v1's numbers).
6. Run records keep each lookup fixture's full record (for `sys_user`, every field of a demo
   user). `runs/` is gitignored, but the M17 public-repo check must keep these out of any
   sanitised example trace; store only sys_id and number in future.

For switchboard (owner to take there):
1. `atf_step_add` / `atf_test_create`: accept `field_values` as an object (39 errors) and
   say in the error how a step-output reference is written.
2. `cmdb_ci_search`: default `className` to `cmdb_ci`, and list valid classes after
   "Invalid CMDB class" (62 errors).
3. "Table not found" hints name `table_find`; when a client offers a subset, that tool may
   be missing. Suggest also naming `table_query` on `sys_db_object`.

For Ollama (upstream): the qwen3.5 tool-call parser fails on some calls with 500 "XML
syntax error" (9 counted runs).
