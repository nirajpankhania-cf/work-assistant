# Assistant run

The product's own entry point. `uv run assistant run --service-url <url> --out <dir>` works the whole queue and writes a submission; `assistant run --task <id>` works one task in a new out folder; `assistant doctor` checks the setup. `assistant doctor` is not built.

## Sub-features

- `run-one` one task end to end through the real write boundary.
- `run-all` the whole dev queue, then the nine gates.
- `run-doctor` the standalone setup check (development only; it reads without a task ID).

## How to get to it (user POV)

- `uv run assistant run --task <id> --service-url <URL> --out runs/verify/<run-id>/assistant`
- `uv run assistant run --service-url <URL> --out runs/verify/<run-id>/assistant`

## Driving it with verify.sh

Preconditions:

- `uv run assistant --help` succeeds.

- **Launch.** Run `$V launch <run-id>`, keep `URL`.
- **Run one.** Run the `--task` command above with `WA-D002`. Exit 0, a submission file in the out folder.
- **Score.** Run `$V score <run-id> <out>/submissions.json`. `WA-D002 passed=True failed_checks=[]`.
- **Run all.** On a new run-id, run the queue command, then score. Exit `0` means all nine gates pass.

## Gotchas

- The out folder holds `submissions.json` and the state folder `state/`. With `--task`, a state folder that was used before is refused.
- `assistant doctor` reads with no task header. Never run it against a run you will score.
