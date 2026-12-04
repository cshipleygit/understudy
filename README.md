<p align="center"><img src="docs/brand/png/readme-banner@2x.png" alt="understudy: teach a small model the part, then grade it" width="100%"></p>

# understudy

**Can a small local model do ServiceNow admin work nearly as well as a frontier model, if the frontier model first writes it a how-to guide?**

understudy measures that. Claude Opus 5.5 solves ServiceNow tasks through an MCP server ([switchboard](https://github.com/cshipleygit/switchboard)). Its work on **train** tasks is distilled into one agent skill (`SKILL.md`) per task family. Then small open-weight models (gemma4:12b, qwen3.5:9b, qwen3.5:4b, via Ollama on a 12 GB GPU) attempt **held-out** tasks with and without the skill. Every result is graded by re-querying a personal developer instance afterwards.

Anyone can write a skill; the point here is the measurement: does it help, by how much, at what cost, and why do the remaining runs fail?

## Results (v1)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="results/headline-dark.png">
  <img alt="Held-out task success by student, without and with the distilled skill; Opus ceiling 91%" src="results/headline-light.png">
</picture>

17 held-out tasks in four families (incident investigation, catalog items, business rules, ATF tests), 3 runs per task per student, 2 for Opus. Everything is graded by exact checks on the instance except the quality of the incident work note, which an LLM judge grades against a written rubric (it agreed with the owner's blind labels on 11/12 calibration and 6/6 fresh held-out cases).

| | no skill | with distilled skill | paired skill effect (95% CI) | cost per successful task |
|---|---|---|---|---|
| qwen3.5:4b | 12% | 24% | +0.12 (+0.02 to +0.24) | $0.0032 |
| qwen3.5:9b | 10% | 35% | +0.25 (+0.12 to +0.41) | $0.0041 |
| gemma4:12b | 14% | 25% | +0.12 (-0.02 to +0.27) | $0.0016 |
| Opus 5.5 (ceiling) | 91% | | | $0.19 |

- The distilled skill helps: clearly for qwen3.5:9b (10% to 35%) and qwen3.5:4b (12% to 24%), at about 2% of the frontier model's cost per success (local cost = GPU energy only, a lower bound). It closes 14-31% of the gap to Opus, not most of it.
- For gemma4:12b the gain isn't distinguishable from zero, and bigger isn't better: the 9B with the skill does better than the 12B (within noise).
- **A skill can switch a model off:** with the catalog and business-rule skills in its prompt, gemma4:12b ends its first turn without acting in 22 of 24 runs. Removing one section of the skill brings the tool call back in 24 of 24 turn-1 replays. Skills need a smoke test per model.
- Without a skill, the small models mostly don't finish (turn limit); with it, what they build is often subtly wrong (business rules that exist but never fire).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="results/by-family-dark.png">
  <img alt="Success by task family for each student, without and with the skill, against the Opus ceiling" src="results/by-family-light.png">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="results/cost-dark.png">
  <img alt="Success rate against cost per successful task: the skill moves every student up and to the cheaper side; Opus 91% at $0.19" src="results/cost-light.png">
</picture>

**Caveats:** 17 tasks give wide intervals, so per-family numbers are directional. The judge is one model checked on 18 owner-labelled cases. Ablation runs are graded by exact checks only.

Full write-up: [docs/write-up.md](docs/write-up.md). Failure analysis: [results/failure-modes.md](results/failure-modes.md). Ablations (tool catalogue size, context, skill delivery, thinking, workflow vs record-level tools, turn cap): [results/ablations.md](results/ablations.md). Per-run data: [results/runs.csv](results/runs.csv).

## How it works

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/pipeline-dark.svg">
  <img alt="Pipeline: Opus solves train tasks, distils its traces into one SKILL.md per family, which must pass a leak check; small local models attempt held-out tasks with and without it; a grader re-queries the instance" src="docs/img/pipeline-light.svg">
</picture>

- **Tasks** (`tasks/`): YAML with fixtures created on the instance, a prompt, and exact checks (fields, links, a rule's effect on a test insert, an ATF run's result). `tasks/split.yaml` fixes train vs test.
- **One loop for every model** (`src/understudy/loop.py`): same system prompt template, a 10-20 tool subset per family, 30 turns, 60 tool calls; everything recorded in a trace.
- **Distillation** (`understudy distill`): Opus reads its own train traces and writes the skill; `understudy leakcheck` fails a skill that contains test-task text or values.
- **Grading** (`src/understudy/grading/`): direct Table API queries, never through the MCP server under test; every run's records are cleaned up and the instance rescanned.
- **Budget**: every Anthropic call goes through a ledger with hard caps; v1 cost about $15 of a $50 cap.

## Reproduce

Needs Python 3.12 with [uv](https://docs.astral.sh/uv/), [Ollama](https://ollama.com), Node.js with a switchboard build, a ServiceNow personal developer instance, and an Anthropic API key for the teacher, distiller and ceiling runs.

```powershell
uv sync
```

```powershell
Copy-Item .env.example .env   # then fill in the values (never commit .env)
```

```powershell
ollama pull gemma4:12b; ollama pull qwen3.5:9b; ollama pull qwen3.5:4b
```

```powershell
uv run understudy doctor
```

```powershell
uv run understudy clean --family F1-incident --init
```

```powershell
uv run understudy run --tasks F1-T04 --model gemma4:12b --condition C1 --skill skills/F1-incident/v1/SKILL.md --skill-version v1 --no-judge
```

```powershell
uv run understudy report --exact-only
```

The batch scripts used for v1 are in `scripts/` (`run_students.py`, `run_ceiling.py`, `run_ablations.py`); `scripts/tag_failures.py` rebuilds the failure analysis and `scripts/make_graphics.py` the other README graphics. Raw traces stay local (`runs/` is gitignored); `results/` holds everything the numbers come from.

Not to be confused with the unrelated `understudy` package on PyPI. This project isn't published there.

## License

MIT © 2026 Chance Shipley
