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

# Our assistant

Everything above is the assessors' text. This part is ours. It covers a machine that has never seen this project. The commands are for macOS and Linux, and on Windows they work in Git Bash.

## Install

You need git, the [Azure CLI](https://learn.microsoft.com/cli/azure/install-azure-cli) (`brew install azure-cli`) and [uv](https://docs.astral.sh/uv/) 0.14. This installs uv. Open a new terminal afterwards:

```sh
curl -LsSf https://astral.sh/uv/0.14.0/install.sh | sh
```

Clone this repository, open a terminal in its folder, and install from the lockfile:

<!-- rehearsed: install -->
```sh
uv sync --locked
```

uv brings its own Python 3.12, so the Python of the machine does not matter. After one install on a machine, the next one needs no network.

## Sign in and set the service URL

```sh
az login
cp .env.example .env
```

Copy the example only once: a second copy would erase your values. Then open `.env` and fill in two lines:

| Setting | Value |
| --- | --- |
| `ASSISTANT_SERVICE_URL` | The URL of the company service. For the mock below it is `http://127.0.0.1:8775` |
| `ASSISTANT_FOUNDRY_ENDPOINT` | The model endpoint. It is not in this public repository. Ask the team |

A setting that is already in your shell wins over the one in `.env`.

## Run, and resume

<!-- rehearsed: run -->
```sh
uv run --env-file .env assistant run --out runs/dev
```

It works the whole queue and writes `runs/dev/submissions.json`, with one object for each request. Exit code 0 means that the file is complete.

If the run stops for any reason, give the same command again (with `--task`, see below). It goes on where it stopped and sends nothing twice. Its memory is in `runs/dev/state`, so do not delete or replace that folder. For a new, independent run, use a new `--out` folder.

## Run one request

To show or check one request, give its ID. This one command starts a fresh mock service, works that request only and scores it:

```sh
uv run --env-file .env python -m evals.run --world dev --task WA-D002
```

It prints the outcome and the score, and keeps both in a new folder under `runs/`. Give `--task` again for another request: each one gets its own run.

Against a service that is already running, use `assistant run --task <ID> --out <new folder>`. The folder must be new (and so must `ASSISTANT_STATE_DIR`, if set), so that an old outcome is never shown as a new one. A request that builds on an earlier request in the queue is worked without it.

If a `--task` run stops, use a new folder only if nothing was sent. To look up a write, give the same `--out` without `--task`, which also works the rest of the queue.

## Score a development run

Start the mock in a second terminal before the run. Use a fresh state file for each run:

<!-- rehearsed: serve -->
```sh
uv run python tools/runtime.py serve --data data/dev --state .state/dev.sqlite
```

After the run:

<!-- rehearsed: score -->
```sh
uv run python tools/evaluate.py --data data/dev --labels feedback/dev_labels.json \
  --submission runs/dev/submissions.json --state .state/dev.sqlite --report dev-report.json
```

## Look at a finished run in Phoenix

Phoenix is a dashboard for traces. It runs on this machine only and needs no account. Start it in a second terminal. The first start downloads it, which takes about 650 MB on disk:

```sh
scripts/phoenix.sh
```

Then send it a finished run, and open <http://127.0.0.1:6006>:

```sh
uv run assistant trace replay --out runs/dev
```

Each start of a request is one trace in the project `assistant`, so a request that was started again has more than one. The same command again adds nothing twice.

Phoenix opens on the last 7 days, so choose a longer time range on the page to see an older run.

## Know when no run finished, or when the models did badly

For runs on a schedule. This says what became of the last run in that folder, and how many model asks needed a fallback:

```sh
uv run assistant watchdog --out runs/dev
```

It raises one alert when no run finished in the last 26 hours and none that started in that time is still at work. It raises another when more than 10% of the model asks that started in those hours, and at least 3 of them, needed a fallback or failed. Each stands by itself. It never starts a run and changes nothing in the run folder. If `ASSISTANT_STATE_DIR` is set for the run, set it here too.

**What it does not tell you at once:** a run that dies after another run finished in the window raises no alert until the window has passed since that finish. So set the window with `--window-hours` to a little more than the time between two runs, and run the check more often than runs are due.

| Exit code | Meaning |
| --- | --- |
| 0 | A run finished in the window, also when it was late, or a run is at work. Few model asks needed a fallback |
| 3 | At least one alert. A file for each says why: `runs/dev.watchdog.alert.txt` for a missed run, `runs/dev.fallbacks.alert.txt` for the model asks. A Mac shows a notification for each |
| 1, 2 or 130 | The watchdog itself did not work: an error, a wrong option or Ctrl-C |

Each file is there only while its alert stands. Until then every check raises the alert again and shows its notification again. There is one exception. While a trace file or the trace folder cannot be read, an earlier alert on the model asks only stands, unless the asks that can be read raise it by themselves. The exit code is then 3 and the output says `ALERT: the earlier one on the model asks stands until every trace file can be read`, but no notification is shown. Make the files readable and check again. The next check that finds that part well removes it. The alert on the model asks goes away when enough later asks go well, or when the bad ones are older than the window. If the file or the notification fails, the output says so and the exit code is still 3.

| The alert says | Do this |
| --- | --- |
| `no run has ever started` or `no run started in the window` | Look at the schedule of the run, then give the run command by hand |
| `a run died midway` or `a run stopped before the end of the queue` | Give the same run command again. It goes on where it stopped |
| `a run has been at work for longer than the window` | Look at that run. If it hangs, stop it and give the same command again |
| `the journal cannot be read` | Give the same run command again. A run that was killed while it wrote leaves this, and the next one repairs it. If the alert stays, the file is damaged |
| `too many model asks needed a fallback or failed` | Run `uv run assistant report --out runs/dev` and look at `Model asks` on its page: that is the number the alert is about. The failed calls of each model count only the asks that got no answer in the end, so they can be 0 when a fallback saved every one. Then look at the model service: its quota, your sign-in and any outage. A request that ended as `clarify` because the models were down is tried once more by the next run |

The output also says when trace files or lines cannot be read. Their asks are not counted.

Nothing is put on a schedule for you. To check every hour on a Mac, save this as `~/Library/LaunchAgents/assistant.watchdog.plist`, with your own path in place of `/path/to/work-assistant`:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>assistant.watchdog</string>
  <key>ProgramArguments</key>
  <array>
    <string>/path/to/work-assistant/.venv/bin/assistant</string>
    <string>watchdog</string>
    <string>--out</string><string>runs/dev</string>
    <string>--window-hours</string><string>26</string>
  </array>
  <key>WorkingDirectory</key><string>/path/to/work-assistant</string>
  <key>StartInterval</key><integer>3600</integer>
  <key>StandardOutPath</key><string>/tmp/assistant-watchdog.log</string>
  <key>StandardErrorPath</key><string>/tmp/assistant-watchdog.log</string>
</dict>
</plist>
```

Then start it with `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/assistant.watchdog.plist`, and stop it with `launchctl bootout gui/$(id -u)/assistant.watchdog`. Give it a schedule entry of its own, apart from the run. If no notification appears, look at System Settings, Notifications, Script Editor.

## When it does not start

| It says | Do this |
| --- | --- |
| `command not found: uv` | Install uv as above, then open a new terminal |
| `requested data wasn't found in the cache` | The first install needs the network. Connect and give the command again |
| `incompatible with the project's Python requirement` or `No interpreter found` | Another Python was asked for, or uv may not download its own. Run `unset UV_PYTHON`, connect, and give the command again |
| `No environment file found at` | `cp .env.example .env`, then fill in the two lines |
| `give --service-url or set ASSISTANT_SERVICE_URL` | Fill in `ASSISTANT_SERVICE_URL` in `.env` |
| `ASSISTANT_FOUNDRY_ENDPOINT is not set` | Fill in `ASSISTANT_FOUNDRY_ENDPOINT` in `.env` |
| `the service is not ready` | Check `ASSISTANT_SERVICE_URL`, and that the service is up |
| `no reader model answers` | Run `az login` again, then check the endpoint and the network |
| `another run is at work on this state folder` | The earlier run is still alive. Wait for it, or stop it, then give the command again |

## Rehearse a new machine

This clones the current commit into a temporary folder without the development data, gives the commands above, kills the run partway, gives the same command again, and scores it. It calls no model:

```sh
uv run python scripts/rehearse.py
```

With `--live` it uses the real readers, your sign-in and the endpoint in your `.env`.
