# F1 incident investigation: first results

**Exact checks only. The LLM judge failed both out-of-sample checks (it agreed with the owner on 2 of 6 and 3 of 6 fresh cases; 5 were needed), so every success rate here is an upper bound on the full success rate (SPEC §5.1).** Note quality is not measured. No judge score is reported.

![Success on held-out tasks, exact checks only](headline-light.png)

## Success on 5 held-out tasks

Exact checks only; judge agreement 2/6 and 3/6 (needed 5); upper bounds.

| Model | No skill | Distilled skill v1 | Skill effect (95% CI) |
|---|---|---|---|
| qwen3.5:4b | 1/15 (7%) | 8/15 (53%) | +0.47 (+0.20 to +0.67) |
| qwen3.5:9b | 1/15 (7%) | 7/15 (47%) | +0.40 (+0.13 to +0.73) |
| gemma4:12b | 3/15 (20%) | 9/15 (60%) | +0.40 (+0.13 to +0.67) |
| Claude Opus 5.5 (ceiling, no skill) | 9/10 (90%) | | |

Student runs: 3 per task and condition. Opus: 2 per task. The skill effect is the mean per-task difference with a paired bootstrap over **5 tasks**, so the intervals are coarse. The Wilson intervals on the chart treat repeats as independent, which they aren't.

## Finishing the task

Exact checks only; judge agreement 2/6 and 3/6 (needed 5); upper bounds.

| Model | Hit a turn, call or time limit (no skill → skill) | Context overflow (no skill → skill) |
|---|---|---|
| qwen3.5:4b | 12/15 → 6/15 | 5/15 → 0/15 |
| qwen3.5:9b | 9/15 → 4/15 | 8/15 → 3/15 |
| gemma4:12b | 7/15 → 0/15 | 1/15 → 0/15 |

None of the 17 runs that overflowed the 32K context succeeded. Much of the gain with the skill comes with fewer runs that never finish.

With the skill, the 4B model did no worse than the 9B one, so these runs don't show success rising with model size.

## Footnotes

1. **A demo record confounds one task.** A record already on the developer instance overlaps one test task; linking it fails an exact check. It caused Opus's only failure. As a sensitivity check only, without that task: Opus 8/8; qwen3.5:4b 1/12 → 6/12; qwen3.5:9b 1/12 → 4/12; gemma4:12b 3/12 → 7/12. The headline keeps every run. (Exact checks only; same judge note and upper bound as above.)
2. **One qwen3.5:9b run with the skill is counted as a model error.** Ollama returned an error and the server log suggests its model runner crashed. The owner decided, before any judging, to keep it counted as a failure.
3. **Three interrupted runs** left no record and were run again; they are listed in `harness_errors.csv`.
4. **Energy** readings are missing for 2 gemma4:12b runs without the skill.
5. **The judge.** It passed an earlier 12-case calibration (after the owner revised three labels having seen its reasons), then failed two fresh checks. Some disagreements trace to faults in this harness: it saw local times only, lacked one record, and the rubric did not say how to grade several work notes.
6. **Harness version.** All test runs used one source version. The report code changed afterwards (reporting only).

Data: `summary.csv`, `runs.csv`, `harness_errors.csv`. Rebuild with `uv run understudy report --exact-only`.
