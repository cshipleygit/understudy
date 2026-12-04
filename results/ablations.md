# Ablations A1-A6 (M15)

A1-A4 and A6 use local students only (no Anthropic calls); A5 also ran Opus 5.5 ($1.92). Success is from the exact checks only, for both arms (when these
runs were reported the F1 judge had failed its out-of-sample check, SPEC 5.3; the repaired judge
passed in M16 but was run on the headline runs only), so F1 figures here are upper bounds on
the SPEC 5.1 success rate and the headline arm's F1 numbers can be higher than in the README. A1-A4 use one test task
per family (F1-T04, F2-T04, F3-T04, F4-T04), 3 repeats, so 12 runs per arm; A6 uses all 5 F1 test tasks, 3
repeats (15 runs per arm). The "headline" arm is the normal-settings run (30 turns, 32K context, default
thinking, family tool subset, skill in the prompt) on the same model, condition and tasks. Arms are pooled over
repeats, so the intervals are Wilson intervals on few runs: all of this is directional, not a significance test.
A5 uses all 4 F2 test tasks (T04-T07): gemma 3 repeats, Opus 2.

## Findings

**A1, full tool catalogue (gemma4:12b, no skill).** Offering every tool the server registers instead of the
10-20 tool subset cut mean partial credit from 0.47 to 0.26 and raised context overflows from 2 of 12 runs to 9
of 12; success was 1/12 against 2/12, too few to tell apart. The expected breakdown with a full catalogue shows
up mainly as context overflow.

**A2, 16K vs 32K context (each student, skill).** At 16K, 14 of 36 runs overflowed the context (none did at
32K), yet success did not fall consistently: gemma 4/12 vs 4/12, qwen3.5:4b 2/12 vs 3/12, qwen3.5:9b 6/12 vs
2/12, all within noise at 12 runs per arm. Overflow is visible at 16K but is not a dependable lever on success;
32K stays the headline setting.

**A3, skill in the prompt vs a read_skill tool (gemma4:12b).** Both delivery routes succeeded 4/12; the tool
route scored higher partial credit (0.64 vs 0.50) but used about six more turns (17.4 vs 11.1) and hit the
turn limit 3 times against 1. Delivering the skill through a tool is no better on success than putting it in the
prompt, so the in-prompt default stands.

**A4, thinking on vs off (gemma4:12b).** Turning thinking off lowered success in both conditions (0/12 vs 2/12
without a skill, 2/12 vs 4/12 with the skill) and partial credit (0.36 vs 0.47, 0.29 vs 0.50), while runs
became much shorter (4.4 vs 11.1 turns with the skill). Thinking helps gemma4:12b on these tasks; the size of
the effect is uncertain with 12 runs per arm.

**A6, 60 instead of 30 turns (F1, all three students).** The higher cap removed every turn-limit ending (38 of 90
runs hit the cap at 30 turns) but raised pooled success only from 5/45 to 9/45 without a skill and from 24/45 to
26/45 with it; the no-skill gain is mostly gemma (3 to 6 of 15). The skill still adds a large gap at 60 turns
(26/45 vs 9/45), so the turn cap does not explain the skill's gain; context overflow rose for the qwen models
(13 of 15 no-skill runs at 60 turns).

**A5, workflow tool vs record-level tools (F2; gemma4:12b and Opus 5.5).** Replacing `catalog_item_build` with the generic `table_create`/`table_update` (which, as run, could write to any table the F2 tiers allow; see the caveats) did not change Opus: 8/8 on both CEIL (no skill) and C1 against 8/8 at headline, but it needed more calls (13.9 against 8.9 per run) and slightly more turns (8.4 against 7.6). Gemma stayed at the floor (0/12 with and without the skill; headline 2/12 and 0/12), so a 12B model's F2 failures are not explained by the workflow tool, and with record-level tools it still makes about 20 calls per run.

A5 caveats: the C1 skill is the unchanged F2 v1 skill, which names `catalog_item_build` (absent in this arm), so C1 here tests that mismatch rather than a record-level skill. Separately, gemma C1 collapses to a one-turn empty answer in 8 of 12 record-level runs and also at headline on these four tasks (2.2 turns per run); this is not caused by A5 and is a lead for M16. **Scope of the record-level arm (corrected in M16).** SPEC 9.4 describes `table_create`/`table_update` on `sc_cat_item`, `item_option_new` and `question_choice`. As run, the arm only restricted tool *names* (`record_level()` in `tools/subset.py`: the F2 subset minus `catalog_item_build`, plus the two generic tools); nothing restricted their `table` argument, so a model could write to any table switchboard's `write,elevated` tiers allow, and neither the prompt nor the skill named the tables. What the 40 runs wrote: Opus only F2 tables (`sc_cat_item` 8 creates, `item_option_new` 36 creates and 4 updates, `question_choice` 32, `io_set_item` 8). Gemma wrote `sc_cat_item` (4), `item_option_new` (4 creates, 1 update), `sc_cat_item_option` (3, in two F2-T04 runs) and `incident` (2, in `20261203-084135-F2-T07-gemma4_12b-C0-66e0`). Both of the last two tables are outside F2's cleanup list, so those records stayed on the PDI until M16 found them (the incidents are deleted; the 3 item options are listed in PLAN.md). All 8 of gemma's `table_update` calls on `sc_cat_item` failed switchboard's input validation because `fields` was sent as a JSON string instead of an object; that is why its edit of the demo item "Loaner Laptop" did not land (record unchanged), not a table restriction. The run grades are unaffected (F2 checks look only at the task's records), and record-level runs now scan, clean and watch every family's tables.

## Tables

### ctx16k

| model | cond | arm | tasks | runs | success | rate [95% CI] | partial | turns | tool calls | hit turn limit | ctx overflow |
|---|---|---|---|---|---|---|---|---|---|---|---|
| gemma4:12b | C1 | headline | 4 | 12 | 4 | 33% [14%, 61%] | 0.50 | 11.1 | 10.2 | 1 | 0 |
| gemma4:12b | C1 | ctx16k | 4 | 12 | 4 | 33% [14%, 61%] | 0.51 | 10.5 | 9.5 | 0 | 3 |
| qwen3.5:4b | C1 | headline | 4 | 12 | 3 | 25% [9%, 53%] | 0.75 | 19.7 | 20.9 | 3 | 0 |
| qwen3.5:4b | C1 | ctx16k | 4 | 12 | 2 | 17% [5%, 45%] | 0.52 | 11.8 | 12.2 | 0 | 5 |
| qwen3.5:9b | C1 | headline | 4 | 12 | 2 | 17% [5%, 45%] | 0.73 | 16.8 | 18.6 | 3 | 0 |
| qwen3.5:9b | C1 | ctx16k | 4 | 12 | 6 | 50% [25%, 75%] | 0.80 | 12.2 | 13.4 | 0 | 6 |

### full-catalogue

| model | cond | arm | tasks | runs | success | rate [95% CI] | partial | turns | tool calls | hit turn limit | ctx overflow |
|---|---|---|---|---|---|---|---|---|---|---|---|
| gemma4:12b | C0 | headline | 4 | 12 | 2 | 17% [5%, 45%] | 0.47 | 16.9 | 16.2 | 3 | 2 |
| gemma4:12b | C0 | full-catalogue | 4 | 12 | 1 | 8% [1%, 35%] | 0.26 | 15.2 | 14.3 | 1 | 9 |

### record-catalogue

| model | cond | arm | tasks | runs | success | rate [95% CI] | partial | turns | tool calls | hit turn limit | ctx overflow |
|---|---|---|---|---|---|---|---|---|---|---|---|
| claude-opus-5-5 | C1 | record-catalogue | 4 | 8 | 8 | 100% [68%, 100%] | 1.00 | 9.1 | 16.6 | 0 | 0 |
| claude-opus-5-5 | CEIL | headline | 4 | 8 | 8 | 100% [68%, 100%] | 1.00 | 7.6 | 8.9 | 0 | 0 |
| claude-opus-5-5 | CEIL | record-catalogue | 4 | 8 | 8 | 100% [68%, 100%] | 1.00 | 8.4 | 13.9 | 0 | 0 |
| gemma4:12b | C0 | headline | 4 | 12 | 2 | 17% [5%, 45%] | 0.30 | 17.0 | 16.1 | 1 | 4 |
| gemma4:12b | C0 | record-catalogue | 4 | 12 | 0 | 0% [0%, 24%] | 0.21 | 20.9 | 20.2 | 3 | 4 |
| gemma4:12b | C1 | headline | 4 | 12 | 0 | 0% [0%, 24%] | 0.13 | 2.2 | 1.2 | 0 | 0 |
| gemma4:12b | C1 | record-catalogue | 4 | 12 | 0 | 0% [0%, 24%] | 0.10 | 7.8 | 6.8 | 1 | 1 |

### skill-tool

| model | cond | arm | tasks | runs | success | rate [95% CI] | partial | turns | tool calls | hit turn limit | ctx overflow |
|---|---|---|---|---|---|---|---|---|---|---|---|
| gemma4:12b | C1 | headline | 4 | 12 | 4 | 33% [14%, 61%] | 0.50 | 11.1 | 10.2 | 1 | 0 |
| gemma4:12b | C1 | skill-tool | 4 | 12 | 4 | 33% [14%, 61%] | 0.64 | 17.4 | 16.8 | 3 | 0 |

### think-off

| model | cond | arm | tasks | runs | success | rate [95% CI] | partial | turns | tool calls | hit turn limit | ctx overflow |
|---|---|---|---|---|---|---|---|---|---|---|---|
| gemma4:12b | C0 | headline | 4 | 12 | 2 | 17% [5%, 45%] | 0.47 | 16.9 | 16.2 | 3 | 2 |
| gemma4:12b | C0 | think-off | 4 | 12 | 0 | 0% [0%, 24%] | 0.36 | 16.5 | 15.8 | 4 | 0 |
| gemma4:12b | C1 | headline | 4 | 12 | 4 | 33% [14%, 61%] | 0.50 | 11.1 | 10.2 | 1 | 0 |
| gemma4:12b | C1 | think-off | 4 | 12 | 2 | 17% [5%, 45%] | 0.29 | 4.4 | 3.4 | 0 | 0 |

### turns60

| model | cond | arm | tasks | runs | success | rate [95% CI] | partial | turns | tool calls | hit turn limit | ctx overflow |
|---|---|---|---|---|---|---|---|---|---|---|---|
| gemma4:12b | C0 | headline | 5 | 15 | 3 | 20% [7%, 45%] | 0.60 | 25.5 | 24.9 | 7 | 1 |
| gemma4:12b | C0 | turns60 | 5 | 15 | 6 | 40% [20%, 64%] | 0.79 | 26.8 | 25.8 | 0 | 3 |
| gemma4:12b | C1 | headline | 5 | 15 | 9 | 60% [36%, 80%] | 0.87 | 17.5 | 16.5 | 0 | 0 |
| gemma4:12b | C1 | turns60 | 5 | 15 | 9 | 60% [36%, 80%] | 0.88 | 18.8 | 17.8 | 0 | 0 |
| qwen3.5:4b | C0 | headline | 5 | 15 | 1 | 7% [1%, 30%] | 0.39 | 29.7 | 29.7 | 12 | 5 |
| qwen3.5:4b | C0 | turns60 | 5 | 15 | 1 | 7% [1%, 30%] | 0.37 | 37.5 | 36.5 | 0 | 13 |
| qwen3.5:4b | C1 | headline | 5 | 15 | 8 | 53% [30%, 75%] | 0.71 | 27.1 | 26.6 | 6 | 0 |
| qwen3.5:4b | C1 | turns60 | 5 | 15 | 10 | 67% [42%, 85%] | 0.77 | 34.9 | 33.9 | 0 | 7 |
| qwen3.5:9b | C0 | headline | 5 | 15 | 1 | 7% [1%, 30%] | 0.40 | 28.9 | 29.1 | 9 | 8 |
| qwen3.5:9b | C0 | turns60 | 5 | 15 | 2 | 13% [4%, 38%] | 0.39 | 29.6 | 30.5 | 0 | 13 |
| qwen3.5:9b | C1 | headline | 5 | 15 | 7 | 47% [25%, 70%] | 0.65 | 23.1 | 24.2 | 4 | 3 |
| qwen3.5:9b | C1 | turns60 | 5 | 15 | 7 | 47% [25%, 70%] | 0.85 | 24.5 | 26.9 | 0 | 4 |
