# Assistant run

The product's own entry point. `uv run assistant run --service-url <url> --out <dir>` works the whole queue and writes a submission; `assistant run --task <id>` works one task on a fresh state file; `assistant doctor` checks the setup. Not built yet (PLAN.md section 6: `run/cli.py`, Day 3; `--task`, Day 6).

## Sub-features

- `run-one` one task end to end through the real write boundary.
- `run-all` the whole dev queue, then the nine gates.
- `run-doctor` the standalone setup check (development only; it reads without a task ID).

## How to get to it (user POV)

- `uv run assistant run --task <id> --service-url <URL> --out runs/verify/<run-id>/assistant`
- `uv run assistant run --service-url <URL> --out runs/verify/<run-id>/assistant`

## Driving it with verify.sh

Preconditions:

- `uv run assistant --help` succeeds. Today it does not: there is no `[project.scripts]` entry in `pyproject.toml`. Report that and stop.

- **Launch.** Run `$V launch <run-id>`, keep `URL`.
- **Run one.** Run the `--task` command above with `WA-D002`. Exit 0, a submission file in the out folder.
- **Score.** Run `$V score <run-id> <out>/submissions.json`. `WA-D002 passed=True failed_checks=[]`.
- **Run all.** On a new run-id, run the queue command, then score. Exit `0` means all nine gates pass.

## Gotchas

- Fill in the exact out-folder layout and submission file name when `run/cli.py` lands. Until then this file has no verified commands.
- `assistant doctor` reads with no task header. Never run it against a run you will score.
