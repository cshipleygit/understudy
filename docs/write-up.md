# Does a frontier model's how-to guide make a small local model useful for ServiceNow work?

*understudy v1 write-up (2026-12-03). Every check is exact (a query on the instance), except
the quality of the F1 work note, which an LLM judge grades with a written rubric. The judge
agreed with the owner's blind labels on 11 of 12 calibration cases and 6 of 6 fresh
held-out cases (needed 10 and 5).*

## The question

Claude Opus 5.5 solves ServiceNow admin tasks through an MCP server (switchboard). Its
traces on **train** tasks are distilled into one agent skill (`SKILL.md`, about 1,400
tokens) per task family. Three small open-weight models running locally on a 12 GB RTX 3060
then attempt **held-out** tasks with and without that skill. Every run is graded by
re-querying a personal developer instance (PDI) afterwards, never by trusting the model's
own report.

## Setup

| | |
|---|---|
| Families (test tasks) | F1 incident investigation (5), F2 catalog item + variables (4), F3 business rules (4), F4 ATF tests (4): 17 held-out tasks; 13 train tasks feed the skills |
| Students | gemma4:12b, qwen3.5:9b, qwen3.5:4b via Ollama, 32K context, thinking on, 3 repeats per task (seeds 1-3) |
| Conditions | C0 no skill; C1 distilled skill v1 in the system prompt; CEIL Opus 5.5, no skill, 2 repeats |
| Same for every model | loop, system prompt template, 10-20 tool subset per family, 30 model turns, 60 tool calls |
| Grading | per-task exact checks on the PDI (fields, links, citations, behaviour of a rule on a test insert, an ATF run's result); every run cleaned up and the PDI rescanned |
| Leakage | test tasks never reach teacher runs, the distiller or a skill; every skill passes `understudy leakcheck` |

## Headline

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../results/headline-dark.png">
  <img alt="Success on held-out tasks by student, without and with the distilled skill" src="../results/headline-light.png">
</picture>

| model | no skill | with skill | paired skill effect (95% CI, task as unit) |
|---|---|---|---|
| qwen3.5:4b | 6/51 (12%) | 12/51 (24%) | +0.12 (+0.02 to +0.24) |
| qwen3.5:9b | 5/51 (10%) | 18/51 (35%) | +0.25 (+0.12 to +0.41) |
| gemma4:12b | 7/51 (14%) | 13/51 (25%) | +0.12 (-0.02 to +0.27) |
| Opus 5.5 (ceiling) | 31/34 (91%) | | |

The skill helps every student, clearly so for qwen3.5:9b (10% to 35%, the whole interval
above zero) and qwen3.5:4b (12% to 24%). For gemma4:12b the gain (14% to 25%) is not
distinguishable from zero: its interval crosses it, because the same skill switches gemma off
in two families (next sections). The skill closes 14% to 31% of the gap to Opus, not most of
it. Size doesn't order the students: the 9B with the skill does better than the 12B, within
noise. With 17 tasks and
repeats that aren't independent, the intervals are wide; per-family numbers are directional.

**What the judge changed.** Before the judge passed its checks, F1 was reported from exact
checks only. Grading the notes failed 7 runs whose checks all passed: 4 gemma and 2
qwen3.5:4b runs with the skill, and 1 Opus run. With exact checks only, gemma with the skill
read 33% and its interval sat above zero. Two of the 7 are borderline: the Opus note said
"1 minute earlier" for a 1-second gap (the rubric fails any factual error), and in one qwen
run the judge misread how a problem link is stored (the exact check shows the link is
there). Both stand as graded: changing the rubric after seeing test results would tune it
to the test.

### By family (successes / runs)

| model, condition | F1 | F2 | F3 | F4 | all |
|---|---|---|---|---|---|
| Opus 5.5, ceiling | 8/10 | 8/8 | 8/8 | 7/8 | 31/34 |
| gemma4:12b, no skill | 3/15 | 2/12 | 0/12 | 2/12 | 7/51 |
| gemma4:12b, skill | 5/15 | **0/12** | 0/12 | **8/12** | 13/51 |
| qwen3.5:9b, no skill | 1/15 | 4/12 | 0/12 | 0/12 | 5/51 |
| qwen3.5:9b, skill | 7/15 | 6/12 | 2/12 | 3/12 | 18/51 |
| qwen3.5:4b, no skill | 1/15 | 5/12 | 0/12 | 0/12 | 6/51 |
| qwen3.5:4b, skill | 6/15 | 5/12 | 0/12 | 1/12 | 12/51 |

- **F1 (investigation) is where the skill helps every student most** (1-3 of 15 to 5-7).
  Without it, most runs never finish: they search in circles and hit the turn limit. With
  it, gemma's links and citations are right more often than its notes are (9 of 15 pass the
  exact checks, 5 also pass the judge).
- **F4 (ATF tests):** the skill takes gemma from 2 to 8 of 12; the qwen models still loop
  on argument-format errors.
- **F3 (business rules) stays near zero.** The rules get created, but they don't behave:
  the skill teaches the simple case and the test tasks need async saves and aborts.
- **F2 (catalog items): gemma does worse with the skill (2 to 0 of 12).** That's not the
  skill's advice being wrong: with this skill in its system prompt, gemma ends its first
  turn without doing anything (next section).

## Why runs failed

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../results/failure-modes-dark.png">
  <img alt="Failed runs by failure mode for each model and condition" src="../results/failure-modes-light.png">
</picture>

Each of the 248 failed runs was tagged into one of seven modes by rules over its trace,
checks and judge result, and the rules were checked by reading transcripts (details, counts and quotes of the
errors in [`results/failure-modes.md`](../results/failure-modes.md)).

1. **A skill can switch a model off.** gemma4:12b with the F2 or F3 skill ended turn 1 with
   a plan in its thinking and no call in 22 of 24 runs. Replaying turn 1 locally: with the
   skill as recorded, 2 of 24 replays make a call; with the same skill minus its "Tool-call
   order" section, 24 of 24 do; the F4 skill, written the same way, never triggers it. The
   qwen models with the same F2 skill were unaffected. A skill has to be smoke-tested on
   each model it's meant for.
2. **Small models without a skill don't finish.** The turn limit is the largest single mode
   without the skill (57 of 135 student failures): guessing CMDB class names in F1,
   retrying the same malformed ATF arguments in F4.
3. **What's built is often subtly wrong.** F3 rules exist but don't fire (an encoded query in
   the JavaScript condition field, an async rule that never saves its note, `throw` instead
   of an abort). qwen3.5:4b with the skill ended 11 of its 12 F3 failures one check short.
4. **Runtime limits are real.** 9 qwen runs died on Ollama's tool-call parser (HTTP 500
   "XML syntax error"), 7 of them the 4B; CUDA out-of-memory stops and a host-memory error
   interrupted the ablation batch.

## What it costs

Local cost is GPU energy only (`nvidia-smi`, 1 Hz) at $0.187/kWh, so it's a lower bound;
Opus is the API bill.

| model, condition | success | cost per run | cost per successful task | mean wall time |
|---|---|---|---|---|
| Opus 5.5, ceiling | 91% | $0.171 | **$0.187** | 35 s |
| gemma4:12b, skill | 25% | $0.0004 | $0.0016 (0.8% of Opus) | 52 s |
| qwen3.5:9b, skill | 35% | $0.0015 | **$0.0041** (2.2%) | 177 s |
| qwen3.5:4b, skill | 24% | $0.0007 | $0.0032 (1.7%) | 95 s |
| gemma4:12b, no skill | 14% | $0.0009 | $0.0069 | 118 s |

The skill makes the local runs cheaper as well as better: shorter runs, fewer calls
(gemma 17.8 to 9.9 calls per run). But a cheap success is only useful if you can tell it
from a failure, and at 24-35% you'd need the same kind of automated check this harness uses
before trusting any of them.

## Ablations (one test task per family unless noted; directional)

Full tables in [`results/ablations.md`](../results/ablations.md). Ablation runs on F1 are
graded by exact checks only (the judge was run on the headline runs), so their F1 numbers
are upper bounds and compare with the exact-check headline figures given there.

| | finding |
|---|---|
| A1 full tool catalogue | gemma without a skill: partial credit 0.47 to 0.26, context overflow 2 to 9 of 12 runs; success 2 vs 1 of 12 |
| A2 16K vs 32K context | overflow 0 to 14 of 36 runs at 16K, success not consistently lower |
| A3 skill via a tool | same success as in the prompt (4/12), more turns; and it avoids gemma's empty first turn |
| A4 thinking off | gemma worse in both conditions (0 vs 2, 2 vs 4 of 12) |
| A5 record-level tools (F2) | generic `table_create`/`table_update` instead of `catalog_item_build` (as run, not limited to F2 tables): Opus unchanged (16/16) with more calls; gemma 0/24 |
| A6 60 turns (F1) | no-skill 5 to 9 of 45, skill 24 to 26 of 45 (exact checks only: ablation runs weren't judged): the cap doesn't explain the skill's gain |

## Limitations

- **The judge is one model with one rubric.** It failed two earlier fresh checks (2/6, 3/6)
  before its evidence and rubric were repaired (UTC and display times, every work note,
  records outside the task); the repaired judge passed 11/12 and 6/6 on cases the owner
  labelled blind. Six fresh cases is a small check; two of the seven notes it alone failed
  are borderline (above). Ablation runs weren't judged.
- 17 held-out tasks, one PDI, three repeats that share a task: wide intervals; per-family
  numbers are directional.
- F1-T07 overlaps a demo problem already on the PDI (footnote in `results/F1-incident-test-notes.md`);
  its runs are kept.
- The skills are v1, distilled once from 6-8 teacher runs per family and never revised; the
  analysing session has seen test results, so any revision must start in a fresh session
  from train data only.
- Local cost counts GPU energy only; 2 of 306 student runs have no energy reading (scaled
  by the cell mean).
- Each family's 10-20 tool subset was chosen before its test runs; other subsets could
  change the numbers (A1 shows the direction for the full catalogue).

## Reproducing

See the README's "Reproduce" section. Raw traces stay local (`runs/` is gitignored: they
contain instance data); every number here comes from `results/runs.csv` and
`results/summary.csv`, which `understudy report` regenerates from them (judge results are
cached, so a re-run costs nothing).
