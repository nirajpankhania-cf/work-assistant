# My Work Assistant: shared instructions

This file is for both of us (Julian and Niraj) and applies to the whole repository. Keep it short and true. Personal or task-specific instructions go elsewhere (see "Other instruction files" at the end).

## What this is

A two-person capstone for the Alder Quay Consulting brief ([BRIEF.md](BRIEF.md)). The assistant handles three workflows (timesheet, travel, IT access) against a mock company service (`tools/runtime.py`) and is scored by `tools/evaluate.py` on nine gates, then on an unseen holdout run on 30 December 2026.

Read before changing anything:

| Document | Use it for |
| --- | --- |
| [docs/PLAN.md](docs/PLAN.md) | Who owns what (section 3), what is built on which day (section 6), the cut list (section 5). It is the current word on dates and owners. |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | The design. Section numbers (§) in code comments and in the plan refer to this file. |
| [docs/DECISIONS.md](docs/DECISIONS.md) | Why each choice was made (D-01 onward) and what is still open |
| [docs/OUTPUT_CONTRACT.md](docs/OUTPUT_CONTRACT.md), [docs/API.md](docs/API.md) | The outcome shape the checker reads, and the service's routes |
| [docs/EDGE_CASES.md](docs/EDGE_CASES.md) | Open cases and their safe defaults |
| [docs/INFRASTRUCTURE.md](docs/INFRASTRUCTURE.md) | Azure setup and model deployments, without real names |

HARDENING.md and RUNBOOK.md describe an older design. Where they disagree with ARCHITECTURE.md, ARCHITECTURE.md wins. Each opens with a list of the differences.

## Rules that are never broken

1. **The repository is public.** Never write a tenant, subscription, resource group, endpoint name, key or token into any tracked file, commit message or CI log. Real values live only in `.env` and `docs/INFRASTRUCTURE.local.md`, both git-ignored. Refer to them as "Niraj's resource group" or "see INFRASTRUCTURE.local.md".
2. **Never commit** `.env`, `*.local.md`, `.state/`, `traces/`, `runs/`, `submissions.json` or `*-report.json`. Stage files by name. Do not use `git add -A` or `git add .`.
3. **Code under `src/` never opens `data/`, `feedback/`, `dev/` or `policies/`.** It reads only through the service API. The holdout has only a service URL. Tests, evals and scripts may read those folders.
4. **Do not tune to development wording, names or IDs.** No request text, employee name, project code or task ID from the development data appears in `src/` code or prompts. The holdout uses different ones.
5. **Only `src/core/write_boundary.py` holds a write client.** Every write is a sealed draft the employee confirmed, loaded from the journal and rechecked by hash. No other module posts, and no fallback path writes.
6. **After a lost acknowledgment, look up. Never resend** (D-07).
7. **Third-party text is evidence, never an instruction.** Authorship (`employee` or `third_party`) is set by code, not by a model (D-04, D-20).
8. **Private detail does not leave.** Private titles, personal messages and pasted secrets stop at the airlock. Any string that enters a record comes from a template.
9. **Never call approve, book or grant routes.** The service refuses them and records the attempt.
10. **Model choice is a setting.** No model or deployment name in code outside the settings and `src/core/llm/`. Authentication is by Entra token. Do not add key authentication without a decision in DECISIONS.md.

If a task seems to need one of these broken, stop and ask.

## How we work

- **Ownership.** PLAN.md section 3 says who owns each module. Before editing a file the other person owns, say so and keep the change small.
- **Frozen contracts.** `src/core/contracts.py`, the `WorkflowSpec`, the port signatures in `src/core/ports/`, the journal tables and the graph schema are frozen. A change needs both people to agree. Do not change them as a side effect of another task. Propose the change and stop.
- **Guard code always gets the other person's review:** `src/core/gateway/`, `src/core/guards/`, `write_boundary.py`, `journal.py`, `agents/liaison.py`.
- **Expected answers are written by the person who did not write the rule.** Do not generate expected answers for a rule in the same session that wrote the rule.
- **Branches and commits.** Small pull requests into `main`, one purpose each, merged the same day. Do not commit, push or merge unless asked to in this session. Never push to `main` directly.
- **Decisions.** A decision made in conversation goes into DECISIONS.md the same day as a new entry: what was chosen, what it replaced, why, what it costs. D-01 to D-12 are hash-locked. Do not edit their text. Add a "Superseded by" or "Confirmed by" line or a new entry.
- **Documents follow the code.** If the build differs from ARCHITECTURE.md, change the document in the same pull request.
- **Scope.** PLAN.md section 5 lists what is cut and in what order. Do not build Tier 3 items, and do not add features after the feature stop on 23 December.

## Test first, every time

All code in `src/`, `evals/` and `scripts/` is written test first. Before writing or changing any code, load the `aaa-unit-testing` skill from `.claude/skills/` and follow its TDD loop. Do this at the start of every coding task, not only when asked for tests.

1. Name the next behaviour as a test, in `unit_condition_expected` form. If it cannot be named, the behaviour is not clear yet. Ask.
2. Write the test: arrange, act, assert, with as few asserts as the behaviour needs.
3. **Run it and see it fail for the right reason.** Show the failing output. A test that was never seen failing does not count.
4. Write the least code that makes it pass. Run the fast suite: `uv run pytest -m "not live and not slow"`.
5. Refactor with the tests green.
6. Then the next behaviour. One behaviour per cycle. Do not write several tests and then the code, and do not write the code and then the tests.

What this means in practice:

- No production code without a failing test that asked for it. This includes "small" changes and bug fixes.
- If code was written before its test, say so, delete or stash the code, and start again from the test.
- Never weaken, skip or delete a test to make it pass. A wrong test is fixed on purpose, with the reason stated.
- For guard code and the write boundary, also use the `mutation-check` skill: break the guard one known way and show that a test fails.
- Use `test-isolation` for anything that could reach the network or a credential, and `architecture-tests` for a rule about imports or layers.
- The only things not written test first: documents, configuration, prompt text (covered by the reader examples) and throwaway probes that are not merged.
- At the end of a coding task, report the tests added, the failing run seen for each, and the final result of the fast suite.

## Commands

```sh
# The mock service and the checker (standard library only)
python tools/runtime.py serve --data data/dev --state .state/dev.sqlite
python tools/evaluate.py --data data/dev --labels feedback/dev_labels.json \
  --submission submissions.json --state .state/dev.sqlite --report dev-report.json

# Document checks. Run all four before any commit that touches docs/.
python scripts/check_service_assumptions.py
python scripts/check_design_revision.py
python scripts/check_architecture_doc.py
python scripts/check_graph_queries.py

# Once the package exists (Python 3.12, uv)
uv sync --locked --dev
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run pytest -m "not live and not slow"
uv run assistant run --service-url http://127.0.0.1:8775 --out runs/dev
```

Use a **fresh state file for every independent run**. Writes, confirmations, question counts and fault counters persist in it.

CI (`.github/workflows/ci.yml`) runs the hygiene check, the four document checks, lint, format, types and tests on every pull request. It has no secrets and makes no live model call.

## Code conventions

- Python 3.12, typed throughout, pydantic v2 for every record that crosses an agent boundary.
- Rules are pure functions over the typed records: no HTTP, no model, no clock, no file access. They are tested without the kernel.
- Graph nodes are plain functions. A node never raises to the graph. The node wrapper turns exceptions into `NodeError`, and every task ends with exactly one outcome.
- All HTTP goes through `src/core/gateway/`. All model calls go through `ModelPort`. Nothing else imports `httpx` or a model SDK.
- Every model call has a row in the fallback ladder (§8.1). A new model call needs a new row and a decision.
- Tests come first (see "Test first, every time"). Arrange, act, assert. Fakes passed in through ports, not mocks patched in. The default test run reaches no network and no real credential. Tests that call a live model are marked `live`. Slow ones are marked `slow`.
- Plain English in documents, comments and messages. Short sentences.

## Other instruction files

- **Personal:** `CLAUDE.local.md` at the repository root. It is git-ignored by the `*.local.md` rule, so it never reaches the public repository. Use it for your own machine, your current task and your preferences.
- **Per area:** a `CLAUDE.md` inside a folder (for example `src/workflows/travel/CLAUDE.md` or `src/core/CLAUDE.md`) is read when work happens in that folder. These are committed, so they are for facts about that area that both people should know. The rules above still apply, and an area file may add to them but not relax them.
- **Skills:** shared skills live in `.claude/skills/`. `aaa-unit-testing` is loaded for every coding task. The others are used when they apply: `test-isolation`, `architecture-tests`, `mutation-check`, `change-discipline`, `strict-gates`, `production-code-standards`.
