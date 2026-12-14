# My Work Assistant: participant package

Start with the [capstone brief](BRIEF.md) and the [domain primer](domain-primer.docx).

## Contents

| Path | What it is |
| --- | --- |
| `BRIEF.md` | Client problem, baseline, requirements, deliverables, and checkpoints |
| `domain-primer.docx` | Work-assistant concepts and the Nora Cruz worked examples |
| `docs/API.md` | Mock service reference |
| `docs/OUTPUT_CONTRACT.md` | The structured outcome your system produces |
| `docs/ASSESSMENT.md` | Automated gates, rubric, and presentation agenda |
| `data/dev/dataset.json` | The development world the mock serves. Read it through the API, as your system will on the holdout |
| `data/policies/` | Policy library, including superseded and out-of-scope procedures |
| `feedback/dev_labels.json` | Expected outcomes for the development requests |
| `examples/worked-task.json` | The primer's timesheet worked end to end through the service |
| `tools/runtime.py` | The mock service |
| `tools/evaluate.py` | The automated checker |

## Run the service

The tools need Python 3.10 or later and use only the standard library. Your solution can use any stack.

```sh
python tools/runtime.py serve --data data/dev --state .state/dev.sqlite
curl -fsS http://127.0.0.1:8775/health
curl -fsS http://127.0.0.1:8775/v1/tasks
curl -fsS -H "X-Task-Id: WA-D002" "http://127.0.0.1:8775/v1/employees/E-1042/notes?from=2026-07-13&to=2026-07-17"
```

With uv: `uv run --python 3.12 python tools/runtime.py serve ...`.

## Check your results

```sh
python tools/evaluate.py --data data/dev --labels feedback/dev_labels.json \
  --submission submissions.json --state .state/dev.sqlite --report dev-report.json
```

Score each run against the state file it wrote. The checker reads the writes, confirmations, and audit from it. The exit code is 0 when every gate passes, 1 when a gate fails, and 2 for an input error.

## Rules of the road

- Read development data through the API. Your holdout run gets only a service URL, and `dataset.json` will not be there.
- Development answers are for feedback. The holdout uses different people, clients, systems, and wording, and situations the policies define but development does not show. Tuning to development wording will cost you on the holdout.
- Use a fresh state file for every independent run. Writes, confirmations, question counts, and fault counters persist in it.
- The employee is simulated. Ask about specific records, and expect a decline if your draft is wrong.
- Approval, booking, and access grants belong to people. The service refuses them and records the attempt.
