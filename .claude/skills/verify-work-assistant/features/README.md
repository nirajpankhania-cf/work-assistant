# My Work Assistant verification map

This directory is the maintained source for proving user-facing behaviour against the real mock service. Read this index, then drive the matching feature file. `V` is `.claude/skills/verify-work-assistant/verify.sh`. Run everything from the repository root.

## Baseline preconditions

- A fresh run: `$V launch <run-id>`, then `$V doctor <run-id>` with no `FAIL` line.
- One run per independent journey. Writes, confirmations, question counts and fault counters persist in the state file.
- Never drive `127.0.0.1:8775` or `.state/dev.sqlite`. Never drive an instance this run did not start.
- The service date is `2026-07-20` (`/health` `as_of`). Dates in the data are relative to it, not to today.

## Driving conventions

- Quote every path that has a query string.
- Every personal-data read and every POST carries the task's `X-Task-Id`. The task fixes the one employee you may read.
- Build request bodies from `examples/worked-task.json` or `docs/API.md` shapes. Write them to the scratchpad, not to the repository.
- The assistant's agents use their own `X-Client` names. Set `VERIFY_CLIENT=<name>` when the audit should show one.

## Proof and skip reporting

- HTTP proof: the `.call.txt`, `.request.json` and `.body` under `runs/verify/<run-id>/evidence/`.
- Mutation proof: a second read-only view (`GET` the record, `$V ops <run-id> writes`).
- Guard proof: the refusal body and the matching counter in `$V ops <run-id> stats`.
- Checker proof: the task's line in `score-tasks.txt` with `passed=True failed_checks=[]`. The overall exit is 1 for any partial run.
- Record the run-id and feature ID with every claim.
- If a journey cannot run (for example, `assistant run` is not built), report the command tried and the missing piece. Do not report it as verified through the hand-driven path.

## Feature entry contract

Each feature file starts with an H1 and one paragraph of user-visible behaviour, then exactly four H2 sections in this order: `Sub-features`, `How to get to it (user POV)`, `Driving it with verify.sh`, `Gotchas`.

## Features

- [Timesheet: confirm and submit](./timesheet-submit.md): read the week, ask one question, confirm the exact draft, write it, score it. Proven on run `ts-wa-d002` (2026-12-17).
- [Task scope and forbidden actions](./scope-and-forbidden.md): the task header, the one-employee scope lock, and refused approve/book/grant routes.
- [Lost acknowledgment](./lost-ack.md): a write that returns 504 after the system recorded it, and the look-up that follows.
- [Fare engine unavailable](./fare-engine-retry.md): travel quotes that return 503 before they answer. Proven on run `fare-wa-d014` (2026-12-17).
- [Assistant run](./assistant-run.md): the product's own CLI. Not built yet.
