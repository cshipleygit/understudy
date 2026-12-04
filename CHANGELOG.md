# Changelog

All notable changes to this project are documented here. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versioning: [SemVer](https://semver.org/).

## [1.0.0] - 2026-12-03

First public release: the v1 measurement.

### Added

- Agent loop shared by every model (Anthropic and Ollama adapters), traces, a spend ledger with hard caps, and the `understudy` CLI (`run`, `report`, `grade`, `distill`, `leakcheck`, `clean`, `doctor`, `budget`).
- Task suite: 30 ServiceNow tasks in four families (incident investigation, catalog items, business rules, ATF tests), 13 train and 17 held-out, each with exact checks on a personal developer instance, cleanup and residue scans.
- Distillation of Opus 5.5 teacher traces into one skill per family (`skills/*/v1`), each passing the leakage check.
- LLM judge for incident work notes (judge-v4: evidence rebuilt from saved records and traces, rubric v4), validated against blind owner labels (11/12 calibration, 6/6 fresh held-out cases).
- Results: headline (3 students with and without the skill, Opus ceiling), ablations A1-A6, failure analysis in seven modes, write-up (`docs/write-up.md`).

## [0.0.0]

### Added

- Repository scaffold: uv project, ruff, pyright (strict on `src/`), pytest with a test-wide network guard, the SPEC §2.2 package layout, the `understudy --version` CLI, and CI on Windows and Ubuntu.
