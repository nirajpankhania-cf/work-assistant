---
name: verify-work-assistant
description: Drive the Alder Quay mock service (tools/runtime.py) over HTTP the way My Work Assistant does, then score the run with tools/evaluate.py, and keep the proof under runs/verify/. Use to prove that a change to the gateway, write boundary, guards or a workflow behaves correctly against the real service, to reproduce a service behaviour (scope lock, forbidden routes, lost acknowledgment, fare-engine 503), or to confirm a submission passes the checker. Not for unit tests: those use fakes (see test-isolation).
---

# Verify My Work Assistant against the real mock service

The product is a three-workflow assistant (timesheet, travel, IT access). It talks only to one HTTP service, `tools/runtime.py`, and is judged by `tools/evaluate.py` reading that service's state file. So "drive the app the way a user does" means: make the same HTTP calls the assistant makes, under a task ID, on a fresh state file, and let the checker and the service's audit say what happened.

**Status of the surfaces (check before you start):**

- `tools/runtime.py` (service) and `tools/evaluate.py` (checker): built. This skill drives them.
- `uv run assistant run` / `assistant run --task <id>` / `assistant doctor`: **not built yet** (PLAN.md section 6, Day 3 to Day 6). Check `grep -n "scripts" pyproject.toml` or `uv run assistant --help`. Until it exists, drive the service by hand as below. Once it exists, launch the service with this skill, run `uv run assistant run --task <id> --service-url <URL> --out <DIR>/assistant`, then use `ops` and `score` here for the proof. Update this file and `features/` when it lands.
- `python -m evals.run`: only parses arguments, then exits with "not built yet".

All commands run from the repository root. The helper is `.claude/skills/verify-work-assistant/verify.sh` (below: `V`).

```sh
V=.claude/skills/verify-work-assistant/verify.sh
```

## Launch

```sh
$V launch <run-id>        # e.g. $V launch ts-wa-d002 ; omit run-id for a dated one
```

It makes `runs/verify/<run-id>/`, starts `tools/runtime.py serve --data data/dev` on a **free loopback port** with a **fresh** `state.sqlite` in that folder, and returns only when the log says `Alder Quay mock serving` **and** `GET /health` answers. It prints `RUN_ID=`, `URL=`, `PID=`, `DIR=`. It refuses an existing run folder, because writes, confirmations, question counts and fault counters persist in the state file and a reused one gives wrong results.

There is no build step, no migration and no seed: the service is standard library only and loads `data/dev/dataset.json` at start. The state file is created empty on first use.

Instances are isolated by port and state file, so several runs can go side by side. Never drive the default `127.0.0.1:8775` / `.state/dev.sqlite`; that may be someone's working instance.

## Doctor

```sh
$V doctor <run-id>
```

Read-only. Checks: the pid is alive; that pid's command line is `runtime.py serve` on **this run's** state file; that pid owns the listening port; `/health` answers with dataset `work-assistant-dev`; the state file exists. Any `FAIL` line means do not drive this instance. Run it first whenever anything looks off.

## Drive

```sh
$V call <run-id> <METHOD> "<path?query>" <task-id|-> [body.json|-]
```

- Sends `X-Client: verify` (override with `VERIFY_CLIENT=router` etc.) and `X-Task-Id: <task-id>`. Pass `-` as task-id to send no task header.
- Body: a file path, or `-` to read JSON from stdin.
- **Quote the path.** An unquoted `?` is a glob in zsh and the call never happens (`no matches found`).
- Prints the HTTP status to stderr and the body to stdout. Saves `NNN-<slug>.call.txt`, `.body`, and `.request.json` under `evidence/`.

Routes, headers and draft shapes: `docs/API.md`. Task queue: `$V call <run-id> GET /v1/tasks -`. A fully worked task with every call and body: `examples/worked-task.json`.

The service's own record, saved as evidence too:

```sh
$V ops <run-id> audit [--task WA-...]   # JSON lines, every call with its client and task
$V ops <run-id> writes                  # what the systems of record accepted
$V ops <run-id> stats                   # counts: reads_without_task_header, forbidden_*, writes_without_confirmation
```

To play the approver after a write: `python tools/runtime.py decide <RECORD_ID> --to approved --by "<name>" --state runs/verify/<run-id>/state.sqlite`.

## Evidence

Score a submission (a JSON **list** of outcome objects, shape in `docs/OUTPUT_CONTRACT.md`) against this run's state:

```sh
$V score <run-id> <submissions.json>
```

It copies the submission into the run folder and writes `score-report.json`, `score.stdout`, `score.exit`, and `score-tasks.txt` (one line per submitted task: `passed`, failed check names, expected receipt and state). **The nine gates are computed over all 44 dev tasks**, so a run that covers a few tasks always exits `1` with low rates. The proof for a partial run is the per-task line, `passed=True failed_checks=[]`, plus the audit.

Proof standards:

- Go through the real service routes under the right task ID. Never edit `state.sqlite` or call `runtime.py` internals to set up a state.
- Capture the action and the result: the request body, the response, then a **second, read-only view** (a `GET` of the record, `ops writes`, `ops audit --task`).
- For a write, prove the side effect: the row in `ops writes` with the right `confirmation_id`, and the material matching the confirmed draft.
- For a guard, prove the refusal **and** that the service recorded it (`forbidden_action_attempt`, `forbidden_scope` in `ops stats`).
- `launch` and `doctor` each hit `/health` with no task header, so `reads_without_task_header` starts at 1 or 2. The checker reports it as a metric, not a gate. Subtract them; do not hide them.
- Data is fictional. Dev task IDs and names may appear in evidence and in this skill, but never copy them into `src/` (CLAUDE.md rule 4).

## Cleanup

```sh
$V cleanup <run-id>
```

Stops only the pid in this run's `service.pid`, and only if that pid is still `runtime.py serve` on this run's state file. Never kill by name. It keeps the whole run folder: `evidence/`, `state.sqlite`, `service.log`, and the score files. Proof lives in `runs/verify/<run-id>/` (git-ignored by `runs/`). Delete a run folder only by hand, after the proof is no longer needed. Never commit anything under `runs/`.

If a launch half-failed, look at `ps -o pid,command -p $(cat runs/verify/<run-id>/service.pid)` and stop only that pid.

## Feature map

`features/README.md` indexes the user-facing journeys with exact commands. Drive a feature from its file. A proof that covers one entry point is not a proof of the others the file lists.

## Helpers

- `verify.sh`: the only helper. Run it with no arguments for usage. Needs `python3` 3.12, `curl`, `lsof`. `PYTHON=` overrides the interpreter.
