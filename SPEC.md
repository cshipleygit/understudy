# understudy: Specification

**Name:** `understudy` (package `understudy`, CLI `understudy`; chosen 2026-11-24, clash check on GitHub/PyPI at M1) · **License:** MIT · **Copyright:** Chance Shipley
**Spec version:** 1.8 · **Status:** Approved baseline (2026-11-24) · Changes after approval need the owner's OK; see the changelog at the end.

understudy measures how much of a frontier model's skill at ServiceNow work carries over to small local open-weight models when the frontier model's work is distilled into an agent skill (`SKILL.md`). It is a public project, so the **measurement is the product**: the harness, the task suite, the graders and the honest numbers. The skills are just the thing being measured.

Keywords used normatively: **MUST**, **MUST NOT**, **SHOULD**, **MAY**.
**[verify]** marks a fact not yet confirmed on this machine, on the PDI or in official docs. The milestone that first relies on it MUST confirm it and record the result in PLAN.md.

---

## 0. Primary sources

| Ref | Topic | URL / location |
|---|---|---|
| SB | switchboard, the owner's own ServiceNow MCP server (the tool layer) | `D:\mcp-refac` (SPEC.md, PLAN.md) |
| SB-TOOLS | switchboard tool catalogue (113 tools) and profiles | `D:\mcp-refac\SPEC.md` §8, §9 |
| MCP-PY | Official MCP Python SDK (`mcp`, v2 line), client docs | https://github.com/modelcontextprotocol/python-sdk · https://py.sdk.modelcontextprotocol.io/client/ |
| OLLAMA | Ollama model library | https://ollama.com/library/gemma4 · https://ollama.com/library/qwen3.5 |
| CLAUDE-API | Anthropic Messages API, tool use, prompt caching, pricing | https://platform.claude.com/docs (fetched through the claude-api skill on 2026-11-21) |
| SKILLS | Agent Skills format (`SKILL.md` with frontmatter) | https://docs.claude.com (Agent Skills overview) **[verify current URL at M8]** |
| R2S | rec2skill, the owner's recording-to-skill project (skill source for C3/C4, §12.2) | `C:\Users\chanc\rec2skill` (SPEC.md 1.0.0 §8 artifacts, §9 runtime) |
| SN-TABLE | ServiceNow Table API (graders and fixtures) | https://www.servicenow.com/docs/r/api-reference/rest-apis/c_TableAPI.html |

Facts confirmed on 2026-11-21:

- `gemma4:12b` exists (7.7–8.0 GB download, 256K context, text + image). The family is tagged "tools" and "thinking".
- `qwen3.5:9b` (6.6–7.6 GB) and `qwen3.5:4b` (3.3–4.0 GB) exist (256K context). The family is tagged "tools" and "thinking".
- The Ollama pages tag capabilities per family, not per size, so tool calling for **each** size is **[verify at M2]**.
- MCP Python SDK: package `mcp`; `Client(StdioServerParameters(command, args, env))`, `list_tools()` (returns `input_schema`), `call_tool()` (returns `content`, `structured_content`, `is_error`). The client probes for 2026-07-28 and falls back to the classic handshake. That matches switchboard's `serveStdio`, which serves both.
- Anthropic prices (per MTok, input / output): Opus 5.5 **$4 / $20**, cache reads $0.20. Sonnet 5.5 **$2 / $10**, cache reads $0.10. Haiku 5.5 $0.10 / $0.50. Batch API is 50% off.
- Opus 5.5 API constraints: thinking can't be disabled; effort defaults to `medium`; `tool_choice` `any`/`tool` returns a 400 (use `auto`); `temperature`/`top_p`/`top_k` are rejected.
- Machine: RTX 3060 12 GB (1.46 GB used at idle), driver 610.60, Python 3.12.10, git 2.54. **Ollama is not installed yet. uv is not installed.**

---

## 1. Goals, non-goals, hypothesis

### 1.1 Research question

> When a frontier model's successful tool-use traces are distilled into one `SKILL.md` per task family, how much of the gap between a small local model and the frontier model does the skill close on **held-out** tasks, and at what cost?

The headline number is **gap closed** = (student+skill − student baseline) / (Opus ceiling − student baseline), per model. It is reported next to the raw success rates, because gap-closed is unstable when the baseline and the ceiling are close.

### 1.2 Goals (v1)

1. A task suite of **30 ServiceNow tasks** in 4 families (§4), each with an automated grader that queries the PDI afterwards. Split into **13 train / 17 held-out test** tasks.
2. One agent loop shared by every model (§3), so the only thing that changes between conditions is the model and the system prompt.
3. Full traces of every run (§6), so any number in the write-up can be traced back to transcripts.
4. Versioned, distilled skills with provenance (§7) and an automated leakage check.
5. Results: success rate, partial score, tool calls, tokens, cost, latency, with confidence intervals (§9). Headline chart: success rate by model size, with vs. without skill, Opus ceiling as a line.
6. A README and a short write-up that a newcomer can read in five minutes, including negative results.

### 1.3 Non-goals (v1)

- No fine-tuning (LoRA is stretch S1 and needs a terms check first, §12).
- No Flow Designer **authoring**: switchboard's Flow tools are read-only (SB §8.12), so the brief's "approval subflow" family becomes the read-and-answer family F5 (§4.5), which is **not in v1** (owner, 2026-11-24).
- No employer instances, data, code or figures. Ever.
- No leaderboard of many models: 3 students + 1 ceiling.
- No agent frameworks (LangChain etc.): a small loop the reader can audit is part of the point.

### 1.4 Relationship to switchboard

switchboard is the system the models use; understudy is the system that measures them. They stay separate repositories, and understudy never edits switchboard.

- switchboard v1 is complete (checked 2026-11-24: switchboard SPEC 1.21, 116 tools, commit `9fa5f19`). Every task family's tools exist. Until switchboard publishes a tagged release, the harness runs `node <SWITCHBOARD_BIN>` and records switchboard's git commit in every trace.
- The **mock MCP server** (§3.5) is only for offline tests.
- The owner declined an agent-eval milestone inside switchboard (2026-11-22), so agent-level evaluation lives only here. Findings about switchboard's tools go to the owner **as proposals** for switchboard; understudy adapts to switchboard as it is.
- The grader never uses switchboard (§5.2), so a switchboard bug can't hide a failed run.

### 1.5 Relationship to rec2skill

rec2skill (R2S) learns a skill from a **human** recording of a task in the ServiceNow UI. understudy learns one from **frontier-model** traces, and it is the measuring stick for both. The three projects tell one story: switchboard is the tools, rec2skill learns from a person, understudy learns from a model and measures which source transfers best to small models. The repositories stay separate and connect only through files (§12.2). In v1.1 the research question widens to: *which source of skill knowledge (frontier-model traces or a human demonstration) closes more of the gap?*

---

## 2. Architecture

### 2.1 Platform

Python 3.12, managed with **uv** (`pyproject.toml` + `uv.lock`). ruff (lint and format), pyright (strict on `src/`), pytest. Windows is the primary OS; CI also runs on Ubuntu.

Dependencies (pinned exact): `mcp` (v2 line), `anthropic`, `ollama`, `httpx`, `pydantic` v2, `pyyaml`, `typer`, `matplotlib`. Nothing else without a Decisions-log row.

### 2.2 Module layout

```
src/understudy/
  cli.py                 # `understudy` entry point (typer)
  settings.py            # env loading, host lock, budget settings
  pdi/client.py          # host-locked REST client for graders and fixtures (NOT the agent's tool layer)
  pdi/cleanup.py         # residue scan and cleanup by run window (§5.4)
  tools/mcp_client.py    # launch switchboard (or the mock) over stdio, list and call tools
  tools/subset.py        # per-family tool allow-lists (§3.3)
  tools/convert.py       # MCP tool schema -> Anthropic tool / Ollama function schema
  models/base.py         # ModelAdapter protocol: one turn in, one normalised turn out
  models/anthropic_.py   # Messages API, manual loop, streaming, caching
  models/ollama_.py      # Ollama chat API with tools
  loop.py                # the agent loop (§3.1)
  prompts/               # system prompt template, skill injection
  trace.py               # trace schema + JSONL writer (§6)
  ledger.py              # Anthropic spend ledger with hard cap (§8)
  tasks/schema.py        # task YAML schema (§4.6)
  tasks/loader.py        # loads tasks, enforces the split
  grading/checks.py      # deterministic check primitives
  grading/judge.py       # LLM judge with rubric (§5.3)
  distill/distiller.py   # traces -> SKILL.md (§7)
  distill/leakcheck.py   # leakage scanner (§7.4)
  report/aggregate.py    # metrics + CIs (§9)
  report/charts.py       # headline + secondary charts
mock_mcp/server.py       # tiny fake ServiceNow MCP server for offline tests
tasks/F1-incident/*.yaml ... tasks/split.yaml
skills/<family>/<version>/SKILL.md + PROVENANCE.json
runs/                                  # raw traces (gitignored)
results/                               # sanitised aggregates, charts, example traces (committed)
tests/unit, tests/integration
```

### 2.3 CLI

| Command | What it does |
|---|---|
| `understudy doctor` | Checks: Ollama reachable, models pulled, VRAM free, switchboard path, `.env` vars present (names only), PDI reachable (one read-only call), ledger state |
| `understudy run --model M --condition C --tasks SEL [--repeats K]` | Runs tasks; writes traces; grades; refuses test tasks for the teacher role |
| `understudy grade RUN_ID` | Re-grades a stored run (graders are deterministic; the judge is cached by input hash) |
| `understudy distill --family F` | Builds the next skill version from **train** traces only |
| `understudy leakcheck --family F --version V` | Runs §7.4; non-zero exit on any hit |
| `understudy report` | Aggregates `runs/` into `results/` (CSV + charts) |
| `understudy clean [--dry-run]` | §5.4 cleanup |
| `understudy budget` | Shows the spend ledger |

---

## 3. The agent loop

### 3.1 One loop for every model

`loop.py` MUST be identical for all models. Per run:

1. Start switchboard (or the mock) over stdio as described in §3.6, with only the family's tiers enabled. List the tools, filter them to the family's allow-list (§3.3), and convert the schemas.
2. Build the system prompt: the base template (§3.4), plus the skill text for condition C1 (or C3 in v1.1).
3. Send the task prompt as the first user message.
4. Repeat: the adapter produces one assistant turn → execute every tool call in it through MCP (in order; parallel calls allowed, results returned together) → append the results → until the model ends its turn without tool calls, or a limit hits.
5. Write the trace, then grade.

**Limits (same for all models):** max 30 model turns, max 60 tool calls, 15 min wall clock, per-tool-call timeout 60 s. A limit hit ends the run as `limit_exceeded` (it still gets graded: partial work counts toward the partial score). A family may use a higher turn limit only if its teacher runs on train tasks show it needs more; this is decided and recorded before any student test run of that family, and applies to every model in that family.

**Tool errors** go back to the model as tool results with `is_error: true` and switchboard's error payload, never as exceptions. Unknown tool names and arguments that fail schema validation are returned as errors too (and counted, §9).

### 3.2 Adapters

**Anthropic (teacher and ceiling):** `claude-opus-5-5`, Messages API, manual loop (the Tool Runner is not used, so the loop stays identical to the Ollama path), streaming with `get_final_message()`, `thinking: {type: "adaptive", display: "summarized"}` (summaries go into the trace for the distiller), `output_config.effort: "high"` (set explicitly, because the default is `medium`), `tool_choice: auto`, top-level prompt caching, `max_tokens` 32000. No server-side `fallbacks`: a fallback would silently change the teacher model. A refusal counts as a failed run, with `stop_reason` recorded. Anthropic's MCP connector is not used, because it needs a remote URL and switchboard is local stdio.

**Ollama (students):** the official `ollama` Python package, `chat(model, messages, tools, options={num_ctx, seed}, think=...)`. `num_ctx` MUST be set explicitly on every call (§10.2). **[verify at M2]**: the exact tool-call response shape, how thinking is returned, and whether `seed` makes runs reproducible.

Both adapters normalise to one `Turn` type: text, tool calls (id, name, args), usage (input, cached input, output tokens), stop reason, latency.

### 3.3 Tool subsets

Every family gets an allow-list of **10–20 switchboard tools** in `tools/subset.py` (draft lists in §4). Students and Opus see the **same** subset. A full-catalogue run (switchboard `admin` profile) is ablation A1 (§9.4); its expected result (small models degrade or overflow their context) is a finding to document, not a bug to fix.

### 3.4 System prompt

One template for every model and condition: the role (ServiceNow admin on a developer instance), the rule to use tools rather than guess, the rule to say when the task can't be done, and a short "finish with a one-paragraph summary" instruction. The skill (C1, or C3 in v1.1) is appended under a `## Skill: <family>` heading. The template is versioned; its hash goes into every trace.

Skill delivery in v1 is **in-context injection**, since each task belongs to exactly one family. Loading the skill through a `read_skill` tool (closer to how Claude loads skills) is ablation A3.

### 3.5 Mock MCP server

`mock_mcp/server.py` implements about 6 fake tools (for example `table_query`, `table_create`, `incident_get`) over stdio with the MCP Python SDK, backed by an in-memory dict. It is used only by offline unit and integration tests. It MUST NOT copy switchboard's descriptions word for word (the mock is a test double, not a second implementation).

### 3.6 Launching switchboard and handling confirmations

- switchboard is started in its **env mode** (switchboard SPEC §3.1) as `node <SWITCHBOARD_BIN>` over stdio. switchboard never loads `.env` itself, so the harness passes an **explicit** environment: `SN_INSTANCE_URL`, `SN_USERNAME`, `SN_PASSWORD` (from understudy's `.env`), `SN_ENVIRONMENT=development` and `SWITCHBOARD_TIERS` = the task's tiers (§4.6). Nothing else from the parent environment is passed.
- `SN_ENVIRONMENT` MUST be set to `development`: switchboard defaults it to `production`, which would make every write need confirmation and block elevated tools.
- Tiers per family: F1 `write`; F2 and F3 `write,elevated` (catalog item definitions and `sys_script` are elevated; update set records are `write`); F4 `write,atf`; F5 none (read only). **[verify at M2]**: the tool list switchboard registers with each tier set.
- **Confirmations** (switchboard SPEC §6.5; deletes, and `catalog_item_build` with `remove`/`removeUnlisted`): the harness does **not** declare the MCP elicitation capability. switchboard then returns a normal result `{ status: "confirmation_required", summary, confirmToken, expiresAt }`, which goes back to the model like any tool result. The model may repeat the identical call with `confirmToken`. Every confirmation request and every confirmed call is logged in the trace and counted (§9.2). No task requires a delete.

---

## 4. Task suite

Each family has 7 tasks, **3 train and 4 test**, except F1, which has 9 (**4 train, 5 test**: its problem-creation scenario was added in SPEC 1.4). The test tasks match the train tasks in structure, but use different parameters and include at least one twist the train tasks don't have (so a skill that just memorises steps doesn't pass for free).

| Family | switchboard tiers | Draft tool subset (final list at the family's milestone) | Grader |
|---|---|---|---|
| F1 Incident investigation | `write` | `incident_get`, `incident_search`, `incident_update`, `incident_add_note`, `problem_search`, `problem_get`, `problem_link_incident`, `change_search`, `change_get`, `cmdb_ci_search`, `cmdb_ci_get`, `cmdb_ci_relations`, `kb_search`, `kb_article_get`, `table_query`, `table_schema`, `record_lookup`, `choice_list`, `table_create`, `problem_create` (20) | links and citations exact + LLM judge for the findings note |
| F2 Catalog item + variables | `write,elevated` | `catalog_item_build`, `catalog_item_export`, `catalog_item_get`, `catalog_search`, `choice_list`, `table_query`, `table_schema`, `update_set_create`, `update_set_set_current`, `update_set_current_get` | deterministic |
| F3 Business rules | `write,elevated` | `dev_artifact_create`, `dev_artifact_get`, `dev_artifact_list`, `dev_artifact_update`, `script_search`, `table_schema`, `table_query`, `update_set_create`, `update_set_set_current`, `update_set_current_get` | behavioural (test insert) |
| F4 ATF tests | `write,atf` | `atf_environment_check`, `atf_step_config_list`, `atf_step_config_get`, `atf_test_list`, `atf_test_get`, `atf_test_create`, `atf_test_update`, `atf_step_add`, `atf_step_update`, `atf_step_reorder`, `atf_suite_create`, `atf_suite_add_tests`, `atf_suite_run`, `atf_run_status`, `atf_run_results` | deterministic + test run result |
| F5 Flow reading (not in v1) | none (read) | `flow_list`, `flow_get`, `flow_action_list`, `flow_execution_list`, `table_query` | LLM judge against an answer key |

### 4.1 F1 Incident investigation

A newly logged incident must be investigated before it's worked: the agent finds the records that help resolve it, links them and writes a findings note. Each task's fixtures plant the evidence on the PDI next to the demo data (some of: the affected configuration item, a recent change on that CI, earlier open incidents with the same symptom, an open problem, a knowledge article) plus at least one distractor (for example a change on a different CI). Every prompt carries the same short investigation guide (what to link, what to attach, what to cite, when to create a problem, what the note must say).
**Links (exact):** `cmdb_ci` = the affected CI; `parent_incident` = the earlier duplicate (when there is one); `parent` = the open problem (switchboard's `problem_link_incident`; the PDI has no `problem_id`, SB 1.9); each related knowledge article **attached** to the incident (a `m2m_kb_task` row). **Problem creation (exact):** when three or more open incidents report the same issue and no open problem covers it, the agent creates a problem and links all of them to it (check type `shared_new_problem`). **Citations (exact):** the work note contains the number of each related change and knowledge article (a change can't be linked: the PDI has no `caused_by` or task-relationship table). **Restraint:** distractors are neither linked nor attached; the note may name a record it ruled out, but mustn't present it as related (judge accuracy gate); no customer comment. **Judge:** `rubrics/F1-findings.md` on the work note: an accuracy gate (nothing wrong or misattributed), completeness (no related record left out), the likely cause and a sensible next step. Test tasks add at least one twist the train tasks don't have.

### 4.2 F2 Catalog item + variables

Create a catalog item in a given catalog and category, with N variables of specified types (single-line text, select box with choices, reference, checkbox, date), mandatory flags and order, in a **non-default update set** (switchboard enforces this for metadata writes, SB §8.13; learning that rule is exactly the kind of thing a skill should teach).
The main tool is switchboard's workflow tool `catalog_item_build` (SB §8.16), which builds the item, its sections and its variables in form order in one call and checks where each write landed. The model still has to create and select an update set, resolve catalog and category names, and get the variable types and choices right. Test twists: a variable set, a reference variable with a qualifier, an update to an existing item. Ablation A5 (§9.4) swaps the workflow tool for record-level writes.
**Checks:** the item exists with the right name, catalog and category; every variable exists with the right type, order, mandatory flag and choices; and everything was captured in a non-default update set. **[verify at M7]**: the `item_option_new` type values and the choice table on the PDI.

### 4.3 F3 Business rules

Create a business rule (table, when, order, condition, script) that implements a stated behaviour, for example "when a P1 incident is created, set field X and add a work note". The tool is `dev_artifact_create` with type `business_rule` (SB §8.11; tier elevated). Test twists: an `async` rule, a condition that needs a `current.changes()` check, an abort action.
**Checks (behavioural):** the grader inserts or updates a test record through the PDI client and checks the effect; it also checks that the rule is active and in a non-default update set. The grader's test records use the prefix `[understudy-grade]` and are deleted afterwards.

### 4.4 F4 ATF tests

Author an ATF test for a stated behaviour (insert or update a record, then assert field values), then run it.
- **Server-side steps only** (record insert, update, query and validation steps). UI steps need the browser client test runner (`switchboard runner`) open during the run, which unattended overnight runs can't guarantee. Which step configs on the PDI are server-side is **[verify at M12]**. Steps that run script also need `elevated` and are not used.
- **Running:** switchboard can't run a single test yet (its backlog M27), so the model must create a temporary suite, add the test, run the suite, poll the status and read the results (`atf_suite_create` → `atf_suite_add_tests` → `atf_suite_run` → `atf_run_status` → `atf_run_results`). Learning that sequence is part of what the skill should teach.
- `sn_atf.runner.enabled` is already `true` on the PDI (switchboard M20).
**Checks:** the test exists with steps in the right order and types; the latest suite run containing it has the result `success`. Cleanup deletes the test and the temporary suite.

### 4.5 F5 Flow reading (not in v1)

Questions about existing out-of-box flows ("which approval does flow X request, and from whom?"). Read-only. The answer key is written by the owner from the Flow Designer UI. Not in v1 (owner, 2026-11-24); kept here as a candidate for later, because it's the only purely read-only family and would make a useful contrast.

### 4.6 Task file format

```yaml
id: F2-T05
family: F2-catalog
split: test                # train | test; must match tasks/split.yaml
prompt: |                  # exactly what the model sees
  ...
fixtures:                  # created before the run, deleted after
  - table: ...
    values: {...}
checks:                    # deterministic, in order; each check has a weight
  - id: item_exists
    type: record_exists
    table: sc_cat_item
    query: name=...
    weight: 2
judge:                     # optional
  rubric: rubrics/F1-note.md
  weight: 2
tiers: [write, elevated]   # switchboard tiers enabled for this run
```

`tasks/split.yaml` is the **only** source of truth for train/test. It is written once at the family's milestone and changed only with a Decisions-log row.

---

## 5. Grading

### 5.1 Outcome

Each run gets: `success` (every check passes and the judge score is ≥ threshold), `partial` (weighted fraction of checks passed, 0–1), and `status` (`completed`, `limit_exceeded`, `model_error`, `harness_error`). Runs with `harness_error` are re-run, not counted, and are listed in the results so nothing is quietly dropped.

### 5.2 Grader independence

Graders and fixtures use `pdi/client.py`: direct Table API calls, host-locked to the PDI (§11), with their own HTTP code. They MUST NOT go through switchboard. Graders are pure functions of the PDI state and the task file, so re-grading gives the same result.

### 5.3 LLM judge

- Used only for the fuzzy parts (the F1 note, F5 answers). The deterministic fields are never judged.
- Model: **`claude-sonnet-5-5`** (Q2, resolved 2026-11-24: the owner left the choice to Claude). Opus is avoided as judge because it is also the teacher and the ceiling (self-preference risk); Sonnet 5.5 is strong enough for a rubric with a short answer, costs half as much, and calibration (below) checks it.
- The judge gets the rubric, the task, the relevant PDI state and the model's final output. It does **not** get the model name or the condition (blinding). It returns structured JSON (`output_config.format`): per-criterion scores and a short reason.
- **Calibration (must pass before judge numbers are reported):** the owner hand-labels 12 outputs; the judge must agree on pass/fail for at least 10 of 12. Otherwise the rubric is revised and calibration repeats.
- If the judge fails calibration or an out-of-sample check, results may be reported from the deterministic checks only. Every table and chart then says "exact checks only", states the agreement the judge reached, and notes that this success rate is an upper bound on the §5.1 success rate. No judge-based number is reported until a fresh check passes.
- Results are cached by input hash.

### 5.4 Instance state and cleanup

- Agent runs use switchboard's dedicated integration user. Grader and fixture calls use the same user unless M4 shows a reason to split them.
- Before each run: a **residue scan** looks for records in the family's tables created by that user since the last clean point. Any residue fails the run as `harness_error`.
- After each run (after grading): delete what the run created (by `sys_created_by` and the run's time window, on the family's table list) and the fixtures; then run the residue scan again.
- Update sets created by runs are deleted together with their `sys_update_xml` rows; the current update set is reset to Default.
- PDIs hibernate and can be reclaimed: fixture creation MUST be idempotent, and `understudy doctor` checks that the PDI is awake.

---

## 6. Traces

One JSONL file per run in `runs/<run_id>.jsonl`, plus `runs/<run_id>.meta.json`:

- **meta:** run_id, task_id, split, family, model, model digest (Ollama) or model id plus `response.model` (Anthropic), condition, skill version and hash, system prompt hash, tool subset hash, switchboard version, harness git commit, settings (num_ctx, effort, think, seed), start and end times, limits.
- **events:** `turn` (text, thinking summary if any, usage, latency, stop reason), `tool_call` (name, args), `tool_result` (truncated preview + full length + is_error + error code), `limit`, `final`.
- **grade:** per-check results, judge output, success, partial.

Traces are the raw material for distillation and for the write-up. Raw traces stay out of git (`runs/` is gitignored). `results/examples/` holds a few **sanitised** traces (instance host replaced with `<pdi>`, sys_ids shortened).

---

## 7. Distillation

### 7.1 Input

`understudy distill --family F` collects that family's **train** traces (teacher runs only, successful ones first, plus up to 2 failed or retried runs, because the errors are informative). The loader MUST refuse any trace whose task is in the test split.

### 7.2 Distiller

Opus 5.5 (effort `high`) gets the traces (compacted: tool calls, args, errors, retries, final outputs, thinking summaries) and a fixed distillation prompt (versioned, hash recorded). It writes one `SKILL.md` per family:

- YAML frontmatter (`name`, `description`) following the Agent Skills format **[verify at M8]**.
- Sections: when to use it; the tool-call order; required fields and their valid values; the update-set rule where relevant; common errors and how to recover from them; a final checklist.
- Size limit: **≤ 1,500 tokens** (small students at 16–32K context can't afford a large skill). The distiller is told the limit; the harness measures it.

### 7.3 Versioning and provenance

`skills/<family>/v<N>/SKILL.md` + `PROVENANCE.json` (trace ids used, distiller model, prompt hash, date, token count, leakcheck result). Versions are never edited in place. v1 is the first distillation; later versions come only from train data (feedback-loop stretch S2 uses train-task student failures, never test).

### 7.4 Leakage controls

1. Test task prompts, fixtures and answer keys never go into teacher runs or distillation prompts (enforced by the loader, §7.1).
2. `understudy leakcheck` scans each skill for: the test tasks' distinctive strings (names, values, and any 8-word span from a test prompt), and the test answer-key values that don't also appear in train tasks. Values listed in `tasks/<family>/public_values.yaml` (platform vocabulary such as valid choice values; reviewed with the family's tasks) are not distinctive. Any hit fails the check; the skill can't be used for test runs until it passes.
3. (No hand-written skill in v1: C2 was dropped on 2026-11-26. If one is ever added, its author writes it from the train tasks only, before seeing that family's test tasks or its distilled skill.)
4. rec2skill recordings (C3/C4) are made **only of train tasks**. The narration must not mention test-task details. A C3 skill passes `understudy leakcheck` like any other skill.

---

## 8. Cost and budget

### 8.1 Cap

**Hard cap: $50 of Anthropic API spend for all of v1.** `ledger.py` records the real cost of every Anthropic call (from `usage`, at the §0 prices; the prices are kept in one table in code). Before every Anthropic run, the harness estimates the worst case (limits × max tokens, capped at a per-run maximum of **$1.50**) and refuses to start if spent + estimate > cap. It warns at $35. As a second guard, the owner sets a $50 spend limit on the API workspace in the Anthropic Console.

### 8.2 Estimate (to be replaced by the M7 pilot's measured numbers)

Assumptions: about 15 turns per run, context growing to about 25K tokens, prompt caching on; about $0.40 per Opus run (about $1.20 without caching, which is why caching is required).

| Item | Runs / calls | Est. |
|---|---|---|
| Smoke + pilot (M3, M7) | ~5 runs | $2 |
| Teacher: 13 train tasks × 2 repeats | 26 runs | $11 |
| Ceiling: 17 test tasks × 2 repeats | 34 runs | $14 |
| Distillation: 4 families + up to 4 revisions | 8 calls | $6 |
| Judge (Sonnet 5.5): F1 outputs | ~250 calls | $3 |
| **Total** | | **≈ $34**, leaving ≈ $16 in reserve |

If the pilot measures more than $0.60 per run, PLAN.md re-plans the repeats before more paid runs happen.

### 8.3 Local cost

Local runs cost no API money, but they aren't free. The harness samples GPU power (`nvidia-smi --query-gpu=power.draw`, 1 Hz) during each run and records Wh. The write-up converts Wh to $ at the owner's electricity rate: **$0.187/kWh**, the sum of the usage-based charges on the owner's bill (generation $0.100 + transmission $0.009 + distribution $0.078). Fixed monthly charges are left out because they don't change with usage. Only GPU power is measured (not the CPU or the rest of the PC), so the local cost is a lower bound, and the write-up says so. It reports **cost per successful task** for every model. That is the "at Z% of the cost" figure in the one-line summary.

---

## 9. Metrics and analysis

### 9.1 Conditions

| ID | Model | System prompt | Tasks |
|---|---|---|---|
| T | Opus 5.5 (teacher) | base, no skill | train |
| C0 | each student | base, no skill (baseline) | test |
| C1 | each student | base + distilled skill (latest version that passed leakcheck) | test |
| ~~C2~~ | (dropped from v1, owner 2026-11-26) | hand-written skill | — |
| CEIL | Opus 5.5 | base, no skill | test |
| CEIL+S (optional, if budget allows) | Opus 5.5 | base + distilled skill | test |
| C3 (v1.1, §12.2) | each student | base + skill generated by rec2skill from the owner's recording of a train task | test |
| C4 (v1.1, optional, §12.2) | no model: rec2skill replays `workflow.json` | — | test tasks the workflow's parameters can express |

Students: `gemma4:12b` (main), `qwen3.5:9b`, `qwen3.5:4b`. Repeats: students **k = 3** (k = 5 if machine time allows), Opus k = 2.

### 9.2 Per-run metrics

success, partial, status, model turns, tool calls, confirmation requests and confirmed calls (§3.6), invalid tool calls (unknown name or failed schema validation), tool errors returned by switchboard, input / cached / output tokens, $ (Anthropic) or Wh (local), wall-clock latency, tokens/s (local), context peak (max prompt tokens / num_ctx).

### 9.3 Statistics

- Success rate per model × condition with **Wilson 95% intervals**, task-level means over repeats.
- Skill effect per model: paired by task (C1 vs C0), bootstrap 95% CI of the mean difference (10,000 resamples, task as the unit).
- With 17 test tasks the intervals are wide (about ±15 points). The write-up says so, and per-family numbers are labelled directional.

### 9.4 Ablations (after the main results; each is small)

| ID | Question | Setup |
|---|---|---|
| A1 | Do small models break with the full tool list? | gemma4:12b, C0, 4 test tasks, switchboard `admin` profile vs the subset |
| A2 | Does context size matter? | each student at 16K vs 32K `num_ctx`, C1 |
| A3 | Skill in the prompt vs loaded by a tool | gemma4:12b, C1 vs `read_skill` tool |
| A4 | Thinking on vs off for students | gemma4:12b, C0 and C1 |
| A5 | Workflow tool vs record-level tools | F2 only: gemma4:12b and Opus, C0 and C1, `catalog_item_build` subset vs a subset with `table_create`/`table_update` on `sc_cat_item`, `item_option_new` and `question_choice` (and no `catalog_item_build`). Measures Anthropic's "fewer, workflow-level tools" guidance with data. Opus only if the budget allows (≈ $3) |
| A6 | Does the turn cap explain the skill's gain? | F1 test tasks, each student, C0 and C1, k = 3, at most 60 model turns (other limits unchanged); reported beside the 30-turn headline, never replacing it |

### 9.5 Outputs

`results/runs.csv` (one row per run), `results/summary.csv`, and charts: **headline** (success rate by model size, C0 vs C1, Opus ceiling as a horizontal band), cost per successful task, tool calls per task, and a failure-mode breakdown (from a manual read of failed transcripts, tagged into about 6 categories). Charts follow the dataviz skill's palette and are readable in light and dark mode.

---

## 10. Local model runtime

### 10.1 Ollama

Ollama on Windows, models pulled by exact tag. Each model's digest is recorded in the trace. Desktop apps that use the GPU are closed during runs; `understudy doctor` warns if more than 1.5 GB of VRAM is in use before a run.

### 10.2 Context

Students start at **`num_ctx` 16384**, raised to 32768 per model only if M2 shows it fits in VRAM without spilling to CPU (setting `OLLAMA_FLASH_ATTENTION=1` and `OLLAMA_KV_CACHE_TYPE=q8_0` is allowed and recorded) **[verify at M2]**. Silent truncation is the main hazard: when a turn's prompt token count reaches 95% of `num_ctx`, the run is flagged `context_overflow` and the flag is reported, never hidden.

### 10.3 Sampling

Vendor default sampling for each model (Opus doesn't accept sampling parameters). Ollama runs set a fixed `seed` per repeat (repeat i uses seed i), so repeats differ but can be reproduced.

---

## 11. Security and data rules

- The only ServiceNow instance is the owner's PDI. Every HTTP call in `pdi/client.py` hard-checks that the host equals `SN_ALLOWED_HOST` and matches `^dev\d+\.service-now\.com$` before sending anything.
- Credentials come only from `.env` (§13) and are never printed, logged or written to traces. Tool results in traces go through a redactor (credential values, `Authorization` headers).
- One failed PDI login → stop and ask the owner (account lockout risk), the same rule as switchboard.
- The PDI's host name is replaced with `<pdi>` in anything committed.
- No employer data. Task fixtures use made-up people and services, or PDI demo data.
- The Anthropic key is read from the environment or an `ant auth login` profile, never from a committed file.

---

## 12. After v1

### 12.1 Stretch

- **S1 LoRA:** fine-tune `qwen3.5:4b` (or the smallest student that fits) on the teacher traces and compare it with skill-only. **Before any work:** the owner reads Anthropic's current commercial and usage terms on training models with outputs, and records the conclusion in the Decisions log. If it isn't clearly allowed, S1 is dropped.
- **S2 Feedback loop:** failed student runs on **train** tasks feed a skill revision (v2, v3 …). Test tasks stay untouched. Report skill version vs test success.

### 12.2 v1.1: rec2skill as a skill source (C3, C4)

Approved by the owner on 2026-11-24. This is scheduled for v1.1, so v1 never waits on rec2skill.

**Hand-off (files only, no shared code):**
- The owner records **one train task per family** with rec2skill and runs it through rec2skill's pipeline (its review step included). rec2skill's model costs fall under rec2skill's own budget, not the $50 cap here.
- `understudy import-rec2skill --family F --from <rec2skill out/<wid>/>` copies `SKILL.md` and `workflow.json` into `skills/<family>/rec2skill-v<N>/`. It writes a `PROVENANCE.json` with the recording id, the train task it demonstrates, the rec2skill version and commit, the switchboard catalog sha256 from `workflow.json`, the token count and the leakcheck result. Imports are never edited by hand; a changed skill means a new import version.
- The import refuses: a recording of a test task; a `workflow.json` that calls a tool outside the family's tool subset (§3.3) — that is reported as incompatible, because the subset is never widened for one condition; and a catalog sha256 that doesn't match the switchboard build used for the runs (unless rec2skill re-maps against it).

**C3 (skill from a human recording):** the same as C1 in every way (loop, prompt template, subset, limits, repeats), except for where the skill came from. The ≤ 1,500-token limit from §7.2 isn't enforced on imports (trimming would change rec2skill's output). The token count is recorded, and skills over the limit are flagged in the results.

**C4 (deterministic replay, optional):** no model. For each test task, `understudy` writes a `params.json` from the task's **prompt** (the inputs an operator would supply), never from the answer key. It then runs `rec2skill run <workflow.json> --params <file> --apply` as a subprocess (argv array, no shell), against the same PDI with the same fixtures, cleanup and graders. If the workflow's parameters can't express a test task, that task is `not_applicable` for C4 and **counted as a failure in the C4 success rate**; the coverage (attempted / all test tasks) is reported next to it. C4 is reported as a reference line, not as a model condition: it shows where a script is enough and where an agent earns its cost.

**Running both projects:** never run rec2skill and understudy against the PDI at the same time. The residue scan (§5.4) runs before and after every C4 run.

---

## 13. Configuration

`.env` (never committed; `.env.example` holds placeholders):

| Variable | Purpose |
|---|---|
| `SN_INSTANCE_URL`, `SN_USERNAME`, `SN_PASSWORD` | PDI, used by graders/fixtures and passed to switchboard in env mode |
| `SN_ALLOWED_HOST` | Host lock (§11) |
| `SWITCHBOARD_BIN` | Path to switchboard's `dist/bin.js` |
| `ANTHROPIC_API_KEY` | Optional if an `ant auth login` profile exists |
| `UNDERSTUDY_BUDGET_USD` | Default 50 |
| `UNDERSTUDY_ELECTRICITY_USD_PER_KWH` | For §8.3 |
| `OLLAMA_HOST` | Default `http://127.0.0.1:11434` |

`SN_ENVIRONMENT` and `SWITCHBOARD_TIERS` are **not** in `.env`: the harness sets them per run when it starts switchboard (§3.6).

---

## 14. Testing strategy

- Unit tests: schema conversion, the loop against scripted fake adapters, the ledger cap, the host lock, the leakcheck, the statistics.
- Integration tests: the full loop with the mock MCP server and a scripted adapter; no network. A marked, opt-in test runs the real Ollama adapter against the mock.
- No test calls the PDI or the Anthropic API by default. Paid or PDI calls happen only in milestone checks, with the owner's OK.
- Synthetic fixtures only in `tests/`.

---

## 15. Open questions

| # | Question | Default until answered |
|---|---|---|
| ~~Q1~~ | Project name | **Resolved 2026-11-24:** `understudy` |
| ~~Q2~~ | Judge model | **Resolved 2026-11-24:** Sonnet 5.5 (§5.3) |
| ~~Q3~~ | Hand-written skills (C2) | **Resolved 2026-11-26:** not in v1 (owner) |
| ~~Q4~~ | Include F5? | **Resolved 2026-11-24:** not in v1 |
| ~~Q5~~ | Electricity rate | **Resolved 2026-11-24:** $0.187/kWh (§8.3) |

---

## 16. Spec changelog

| Version | Date | Change |
|---|---|---|
| 1.0-draft | 2026-11-21 | First draft from the M0 scoping answers (interleave with switchboard; Python; $50 cap; families F1–F4 with optional F5, recommended by Claude and accepted as a draft) |
| 1.0-draft.2 | 2026-11-24 | rec2skill as a skill source in v1.1: §0 source R2S, §1.5, §7.4 item 4, §9.1 conditions C3/C4, §12.2 (owner approved 2026-11-24). The switchboard-review proposals (PLAN.md handoff items 1–7) are still pending |
| **1.0** | 2026-11-24 | **Approved by the owner.** The seven switchboard-review updates applied: §1.4 (switchboard v1 complete, no interleave; agent evals live only here), §3.1/§3.5 and new §3.6 (env-mode launch with `SN_ENVIRONMENT=development` and per-family `SWITCHBOARD_TIERS`; confirmation via `confirmToken`, logged and counted), §4 table (tiers instead of switchboard milestones; F2 and F4 subsets), §4.2 (`catalog_item_build`), §4.3 (`dev_artifact_create` type `business_rule`), §4.4 (server-side steps, temporary-suite runs), §9.2 (confirmation counts), §9.4 (ablation A5), §13 (tier variables set per run). Q2 resolved: Sonnet 5.5 judge |
| 1.1 | 2026-11-24 | Owner answers: Q1 name `understudy` (renamed from distill-eval, CLI `dx`; env vars `UNDERSTUDY_*`, grader prefix `[understudy-grade]`); Q3 C2 hand-written skill for F1 in v1 (§7.4, §9.1); Q4 F5 not in v1 (§1.3, §4.5); Q5 $0.187/kWh (§8.3) |
| 1.2 | 2026-11-24 | Owner approved two M4 findings: §7.4 item 2 exempts the per-family public vocabulary list from the distinctive-value test; §2.1 drops `pandas` (CSV via the standard library) |
| 1.3 | 2026-11-26 | Owner approved: F1 becomes **incident investigation** (§4.1 rewritten; §4 table: 20-tool subset, links/citations + judge); the hand-written skill condition C2 is dropped from v1 (§1.5, §2.2, §3.1, §3.4, §7.4 item 3, §9.1, §15 Q3) |
| 1.4 | 2026-11-26 | Owner approved: F1 links related KB articles (attached, `m2m_kb_task`) and creates a problem when 3+ open incidents share an issue with no open problem (new check type `shared_new_problem`); F1 tool subset swaps `user_search`/`group_search` for `table_create`/`problem_create`; the judge grades completeness again (rubric v3); F1 grows to 9 tasks (4 train / 5 test), the suite to 30 (13 / 17); §8.2 estimate updated |
| 1.5 | 2026-11-26 | Owner approved: §4.1 Restraint no longer forbids naming a distractor; the `no_distractor_cited` / `no_future_change_cited` checks are removed (they penalised notes that say a record was ruled out). Linking a distractor stays caught exactly, presenting one as related by the judge's accuracy gate. Prompts unchanged, so M7 teacher traces stay valid |
| 1.6 | 2026-11-28 | Owner approved: §5.3, after a failed judge calibration or out-of-sample check, results may be reported from the deterministic checks only, labelled "exact checks only" with the judge's agreement and the upper-bound note (both M9 out-of-sample checks failed: 2/6, 3/6) |
| 1.7 | 2026-11-28 | Owner approved after the M9 design review: §3 allows a higher turn limit for a family whose teacher runs show it needs one, fixed before its student test runs; §9.4 adds ablation A6 (F1 at 60 turns, beside the headline) |
| 1.8 | 2026-12-03 | Owner approved before publishing: §0, §1.2 item 6 and §8.3 reworded neutrally ("a public project"; a write-up "a newcomer can read in five minutes"; "the one-line summary"). No change to the design or the measurements |
