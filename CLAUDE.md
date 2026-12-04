# understudy: rules for every session

Eval harness that measures skill distillation from Opus 5.5 to small local models on ServiceNow tasks. Python 3.12 + uv. MIT, © Chance Shipley. The project brief (the owner's original) is at the bottom of this file; SPEC.md is the detailed, approved version of it.

## Start and finish of every session

- Read **PLAN.md first**. Work on **one milestone** only (the one named in its Status block unless the owner says otherwise).
- Read only the SPEC.md sections your milestone cites. Use the model and effort setting PLAN.md recommends for it.
- Before ending: update PLAN.md (milestone checklist, Status block incl. budget spent, platform facts, Decisions log if anything was decided, Handoff notes).
- The owner is on a usage-limited plan: be focused; don't re-research what PLAN.md or SPEC.md already records.

## Spec

- SPEC.md changes need the **owner's explicit approval**. Propose exact wording; once approved, add a row to the SPEC changelog.
- Anything marked **[verify]** must be confirmed before code relies on it, and recorded in PLAN.md.

## Measurement integrity (non-negotiable)

- **No leakage:** test tasks (per `tasks/split.yaml`) never go into teacher runs, distillation inputs, distillation prompts or hand-written skills. Don't paste test-task text into chat context while working on a skill. Every skill must pass `understudy leakcheck` before test runs.
- `tasks/split.yaml` changes only with a Decisions-log row.
- Same loop, same system prompt template, same tool subset, same limits for every model in a comparison. Record every setting in the trace.
- Never drop, hide or re-run a run to improve a number. Only `harness_error` runs are re-run, and they are listed.
- Report negative and null results as plainly as positive ones.

## Money (non-negotiable)

- Hard cap **$50** of Anthropic API spend for v1 (SPEC §8). Every paid run goes through `ledger.py`; nothing calls the Anthropic API around it.
- Paid checks need the owner's OK first, with an estimate. Update "Budget spent" in PLAN.md after each one.
- Tests never call the Anthropic API.

## PDI and data rules (non-negotiable)

- The only ServiceNow instance is the owner's PDI, the same one switchboard uses. Its host comes from `.env` (`SN_ALLOWED_HOST`); every request hard-checks it first. Never any company or customer instance, data, code or internal figures.
- Credentials come only from `.env`. **Never print, log, echo, copy or write their values** into any file, doc, trace, fixture, commit or message. Don't `cat`/Read `.env`. Refer to variables by name only.
- After one failed login (401), stop and ask the owner. No retries (account lockout).
- Never type a password anywhere. For the PDI UI, open it in the browser pane and ask the owner to sign in.
- Grader test records use the prefix `[understudy-grade]`; every run is cleaned up afterwards and the residue scan must be clean (SPEC §5.4).
- The PDI host name never appears in committed files: use `<pdi>`. `runs/` (raw traces) stays gitignored.

## switchboard (the tool layer)

- switchboard lives in `D:\mcp-refac` and is its own project with its own rules. **Don't edit it from here.** Findings about its tools become proposals in this repo's PLAN.md handoff notes for the owner to take to switchboard.
- Reading switchboard's SPEC.md and PLAN.md is fine (it's the owner's own project). Graders never call switchboard.
- Don't open or reference any other ServiceNow MCP codebase (switchboard's clean-room list applies here too).

## Coding conventions

- Python 3.12, type hints everywhere, pyright strict on `src/`, ruff lint + format. Pydantic v2 models for tasks, traces and settings.
- Small modules in the SPEC §2.2 layout. No agent frameworks. New dependencies need a Decisions-log row.
- Anthropic calls via the official `anthropic` SDK only; Ollama via the official `ollama` package; MCP via the official `mcp` package.
- No `shell=True`, no `eval`/`exec`.
- Tests: pytest with network disabled by default; the mock MCP server and scripted adapters; synthetic fixtures only.
- Commit only when the owner asks. Commit messages end with the attribution line from the session instructions.

---

# Skill Distillation Eval — Project Brief (owner's original)

## Goal
Measure how much of a frontier model's ability on ServiceNow tasks transfers to small local
open-weight models when the frontier model's work is distilled into an agent skill (SKILL.md).
This is a public project, so the **measurement** is the point:
anyone can write a skill; this project shows, with numbers, whether it helps.

## Hard constraints
- Run everything against a **personal ServiceNow developer instance (PDI)**. No employer
  instances, data, code, or internal figures anywhere in this repo — it will be public.
- Use my own ServiceNow MCP server (personal version) as the tool layer.
- Keep held-out test tasks out of the teacher traces and distillation prompts (no leakage).

## Hardware
- Windows, NVIDIA RTX 3060, 12 GB VRAM (~1.4 GB used by desktop apps — close them during runs).
- Local models served via Ollama.

## Models
| Role | Model |
|---|---|
| Teacher / ceiling | Claude Opus 5.5 (Anthropic API) |
| Main student | gemma4:12b |
| Second student | qwen3.5:9b |
| Small student | qwen3.5:4b |

Start students at 16–32K context. Give each task family a trimmed subset of 10–20 MCP tools
(small models fail with hundreds of tools — document this as a finding).

## Pipeline
1. **Task suite** — 20–30 ServiceNow tasks, each with an automated check that queries the PDI
   afterward (catalog item + variables exist, business rule fires on a test insert, approval
   subflow definition is correct, ATF test passes). Fuzzy tasks (e.g. incident triage) use an
   LLM judge with a written rubric. Split into **train** and **held-out test** sets.
2. **Teacher runs** — Opus solves train tasks through the MCP server; log full traces
   (tool calls, args, errors, retries, final output).
3. **Distill** — Opus reads traces and writes one SKILL.md per task family (steps, required
   fields, common errors, tool-call order). Version the skills.
4. **Student runs** — each student on test tasks under: no skill (baseline), distilled skill,
   Opus (ceiling), optional hand-written skill.
5. **Measure** — success rate, tool calls/task, tokens, cost, latency. Headline chart: success
   rate by model size, with vs. without skill. README + short write-up.

Instance state: reset or clean up PDI records between runs so tasks don't contaminate each other.

## Stretch (after v1)
- LoRA fine-tune a small model on teacher traces vs. skill-only (check Anthropic's terms on
  training with model outputs first).
- Automated loop: failed student runs feed back into skill revisions.

## First milestone
Ollama installed, `gemma4:12b` pulled, and the model successfully calls ONE MCP tool against
the PDI. Then scaffold: task definitions, runner, grader, results chart, first 10 tasks.
