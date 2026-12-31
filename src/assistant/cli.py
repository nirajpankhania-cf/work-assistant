"""The `assistant` command (ARCHITECTURE.md §8.3, §9.1)."""

import argparse
import os
import sys
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path

from assistant.agents import Setup, models_for, policies_read, start
from assistant.lease import Busy, held
from core.contracts import Outcome
from core.gateway.client import ScopeRefused, TaskGateway, read_queue
from core.journal import RunJournal
from core.ports.model import ModelPort
from core.ports.service import ServiceFailure
from core.run.alarm import TimeUp, no_longer_than
from core.run.queue import Received, by_time, usable
from core.run.receipts import fresh_states
from core.run.runner import ANOTHER_RUN, Limits, is_open, run_queue
from core.run.start import (
    WRITES_OFF,
    Patient,
    check_readers,
    check_state_folder,
    day_of_the_run,
    served_policies,
    tried,
)
from core.run.submission import SUBMISSION, write_submission
from core.run.worker import RunStopped, Worker
from core.telemetry.tracing import trace_file

A_DAY = 86_400
A_YEAR = 8784  # in hours
# A new folder knows nothing of a write sent from the old one, so it would report that nothing was sent.
NEW_FOLDER = (
    "With --task, use a new folder only if nothing was sent. "
    "To look up a write, give the same --out without --task"
)


def _seconds(given: str) -> float:
    try:
        seconds = float(given)
    except ValueError:
        seconds = 0
    if not 0 < seconds <= A_DAY:  # also true of "nan". The system's own timers refuse very long times.
        raise argparse.ArgumentTypeError("not a number of seconds up to a day")
    return seconds


def _hours(given: str) -> float:
    try:
        hours = float(given)
    except ValueError:
        hours = 0
    if not 0 < hours <= A_YEAR:
        raise argparse.ArgumentTypeError("not a number of hours up to a year")
    return hours


class _Once(argparse.Action):
    """argparse keeps the last value of a repeated option, so the others would be dropped without a word."""

    def __call__(
        self,
        parser: argparse.ArgumentParser,
        namespace: argparse.Namespace,
        values: object,
        option_string: str | None = None,
    ) -> None:
        if getattr(namespace, self.dest) is not None:
            parser.error(f"give {option_string} only once")
        setattr(namespace, self.dest, values)


def parser() -> argparse.ArgumentParser:
    commands = argparse.ArgumentParser(prog="assistant")
    named = commands.add_subparsers(dest="command", required=True)
    run = named.add_parser("run", help="work through the whole queue and write submissions.json")
    run.add_argument(
        "--out", type=Path, required=True, help="the output folder. The same folder again resumes"
    )
    run.add_argument(
        "--task", action=_Once, help="work only the request with this ID. Needs a new --out folder"
    )
    run.add_argument("--service-url", help="the company service. Default: ASSISTANT_SERVICE_URL")
    run.add_argument("--replay", type=Path, help="play back recorded model replies. Local service only")
    # PLACEHOLDERS, until a run with the live readers is timed (PLAN.md section 9).
    run.add_argument(
        "--request-seconds",
        type=_seconds,
        default=os.environ.get("ASSISTANT_REQUEST_SECONDS") or "300",
        help="the most one request may take",
    )
    run.add_argument(
        "--run-seconds",
        type=_seconds,
        default=os.environ.get("ASSISTANT_RUN_SECONDS") or "3600",
        help="the most the whole queue may take",
    )
    report = named.add_parser("report", help="write metrics.json and report.html about a finished run")
    report.add_argument("--out", type=Path, required=True, help="the output folder of that run")
    report.add_argument("--prices", type=Path, help="a JSON file with the USD price of each model's tokens")
    graph = named.add_parser("graph", help="draw the evidence behind one request of a finished run")
    graph.add_argument("--out", type=Path, required=True, help="the output folder of that run")
    graph.add_argument("--task", required=True, help="the ID of the request")
    show = named.add_parser("show", help="write show.html, to watch one request of a finished run")
    show.add_argument("--out", type=Path, required=True, help="the output folder of that run")
    trace = named.add_parser("trace", help="look at the traces of a finished run in Phoenix")
    replay = trace.add_subparsers(dest="verb", required=True).add_parser(
        "replay", help="send the traces of a finished run to a Phoenix on this machine"
    )
    replay.add_argument("--out", type=Path, required=True, help="the output folder of that run")
    replay.add_argument(
        "--phoenix-url",
        default="http://127.0.0.1:6006",
        help="where scripts/phoenix.sh says it is. This machine only. Default: %(default)s",
    )
    watchdog = named.add_parser(
        "watchdog",
        help="raise an alert when no run finished in time, or when too many model asks needed a fallback",
        description="Says what became of the last run, and raises an alert when no run finished in the"
        " window. A run that dies after another run finished in the window raises no alert until the window"
        " has passed since that finish. So set the window to a little more than the time between two runs,"
        " and run this check more often than runs are due. It also raises an alert when too many"
        " of the model asks that started in the window needed a fallback or failed.",
    )
    watchdog.add_argument("--out", type=Path, required=True, help="the output folder of the runs")
    watchdog.add_argument(
        "--window-hours",
        type=_hours,
        default="26",  # for one run a day
        help="the longest time between two finished runs. Default: %(default)s",
    )
    return commands


def main(argv: Sequence[str] | None = None) -> int:
    """Exit 0: the file is complete. 1: it is not. 2: the run did not start or cannot go on. 130: Ctrl-C.
    3: `watchdog` raised an alert."""
    options = parser().parse_args(argv)
    try:
        if options.command == "report":
            return _report(options, os.environ)
        if options.command == "graph":
            return _graph(options, os.environ)
        if options.command == "show":
            return _show(options, os.environ)
        if options.command == "trace":
            return _trace_replay(options, os.environ)
        if options.command == "watchdog":
            return _watchdog(options, os.environ)
        return run(options, os.environ)
    except RunStopped as stopped:
        return _failed(2, str(stopped))
    except KeyboardInterrupt:
        one = options.command == "run" and options.task is not None
        next_step = NEW_FOLDER if one else "The same command goes on"
        return _failed(130, f"stopped by hand. {next_step}")
    except OSError as failed:  # the outcomes are in the journal, so the same command again writes the file
        return _failed(1, f"the output file cannot be written: {type(failed).__name__}")
    except Exception as failed:  # its text may hold anything
        return _failed(1, f"stopped by an error: {type(failed).__name__}")


def _report(options: argparse.Namespace, settings: Mapping[str, str]) -> int:
    from assistant.ops_report import report  # here, so that a fault in the report can never stop a run

    _say(report(options.out, _state_folder(options, settings), options.prices))
    return 0


def _graph(options: argparse.Namespace, settings: Mapping[str, str]) -> int:
    from assistant.evidence_graph import draw

    _say(draw(options.out, _state_folder(options, settings) / "graph.sqlite", options.task))
    return 0


def _show(options: argparse.Namespace, settings: Mapping[str, str]) -> int:
    from assistant.show_request import show

    state_folder = _state_folder(options, settings)
    _say(show(options.out, state_folder, state_folder / "graph.sqlite"))
    return 0


def _trace_replay(options: argparse.Namespace, settings: Mapping[str, str]) -> int:
    from assistant.trace_replay import replay

    _say(replay(_state_folder(options, settings), options.phoenix_url, datetime.now(UTC)))
    return 0


def _watchdog(options: argparse.Namespace, settings: Mapping[str, str]) -> int:
    from assistant import alert
    from assistant.watchdog import watch

    show = partial(alert.notify, alert.OSASCRIPT)
    window = timedelta(hours=options.window_hours)
    exit_code, said = watch(options.out, _state_folder(options, settings), window, show)
    _say(said)
    return exit_code


def _state_folder(options: argparse.Namespace, settings: Mapping[str, str]) -> Path:
    return Path(settings.get("ASSISTANT_STATE_DIR") or options.out / "state")


def run(options: argparse.Namespace, settings: Mapping[str, str]) -> int:
    url = options.service_url or settings.get("ASSISTANT_SERVICE_URL", "")
    if not url:
        raise RunStopped("give --service-url or set ASSISTANT_SERVICE_URL")
    writes_enabled = _writes_enabled(settings)
    state_folder = _state_folder(options, settings)
    check_state_folder(state_folder, writes_enabled=writes_enabled)
    # Before the queue is read, so that two runs never work at once. After a kill this waits up to 10 seconds.
    try:
        with held(state_folder, uuid.uuid4().hex) as journal:
            return _work_the_queue(
                url, options, settings, state_folder, journal, writes_enabled=writes_enabled
            )
    except Busy:
        raise RunStopped(ANOTHER_RUN) from None


def _work_the_queue(
    url: str,
    options: argparse.Namespace,
    settings: Mapping[str, str],
    state_folder: Path,
    journal: RunJournal,
    *,
    writes_enabled: bool,
) -> int:
    # One request is shown as new work. An outcome from before would pass for one, so the folder must be new.
    # A request is started only when it is worked, so a run that stopped before that left the folder usable.
    if options.task is not None and journal.started_tasks():
        raise RunStopped(f"the state folder has already been used. {NEW_FOLDER}")
    try:
        with no_longer_than(options.request_seconds):
            prepared = _prepared(url, options, settings, state_folder, writes_enabled=writes_enabled)
    except TimeUp:
        raise RunStopped("the start checks did not end in time") from None
    if prepared is None:
        write_submission(options.out, ())
        with suppress(Exception):  # the file is complete, and a lease nobody lets go runs out by itself
            journal.release(datetime.now(UTC), finished=True)
        return 0
    tasks, setup = prepared

    def last_read(outcomes: Sequence[Outcome]) -> Sequence[Outcome]:
        try:
            with no_longer_than(options.request_seconds):
                last, all_read = fresh_states(outcomes, tasks, partial(TaskGateway, url), time.sleep)
        except TimeUp:
            last, all_read = outcomes, False
        if not all_read:
            _say("warning: some receipts were not read again, so their states may be old")
        return last

    def still_there() -> None:
        """The start checks again. Raises RunStopped when the service or every reader is down."""
        try:
            with no_longer_than(options.request_seconds):
                day_of_the_run(_router(url, tasks))
                models = models_for(url, options.replay, settings)
                check_readers(_open(tasks, setup.state_folder), setup.on, models, _checked(url, models))
        except TimeUp:
            raise RunStopped("the service or the readers do not answer in time") from None

    worker = Worker(partial(start, setup))
    try:
        outcomes = run_queue(
            tasks,
            worker,
            setup.state_folder,
            Limits(options.request_seconds, options.run_seconds),
            journal=journal,
            now=lambda: datetime.now(UTC),
            clock=time.monotonic,
            keep=partial(write_submission, options.out),
            fresh=last_read,
            tell=_tell,
            still_up=still_there,
        )
    finally:
        worker.stop()
    if left := len(_open(tasks, state_folder)):
        if options.task is None:
            _say(f"warning: {left} requests are not finished. The same command goes on with them")
        else:  # the same command is refused now, and a new folder starts from nothing
            _say(
                "warning: the request is not finished. "
                "Run it in a new folder, but only if nothing was sent from this one"
            )
    if untraced := sum(not trace_file(state_folder, task["task_id"]).is_file() for task in tasks):
        _say(f"warning: {untraced} requests have no trace file")
    _say(f"{len(outcomes)} outcomes written to {options.out / SUBMISSION}")
    return 0


def _prepared(
    url: str,
    options: argparse.Namespace,
    settings: Mapping[str, str],
    state_folder: Path,
    *,
    writes_enabled: bool,
) -> tuple[Sequence[Received], Setup] | None:
    """The checks before the first request (§9.1). None: the queue is empty. Raises RunStopped."""
    models = models_for(url, options.replay, settings)
    queue = _queue(url)
    if not isinstance(queue.get("tasks"), list):
        raise RunStopped("the service gives no list of requests")
    tasks, unusable = usable(queue)
    if unusable:
        _say(f"warning: {unusable} queue rows cannot be used and are not in the file")
    if unusable and not tasks:
        raise RunStopped("no row of the queue can be used")
    queued = tasks
    if options.task is not None:
        tasks = tuple(task for task in queued if task["task_id"] == options.task)
        if not tasks:
            raise RunStopped(f"no request in the queue has the ID {options.task}")
    if not tasks:
        _say("warning: the queue is empty")
        return None
    router = _router(url, (*tasks, *queued))  # the chosen one first
    on = day_of_the_run(router)
    check_readers(_open(tasks, state_folder), on, models, _checked(url, models))
    if not writes_enabled:
        (state_folder / WRITES_OFF).touch()
        _say("warning: writes are off, so nothing will be sent")
    policies = served_policies(router)
    for workflow, values in policies_read(policies, on).unread.items():
        why = f"their policy could not be read: {', '.join(values)}"
        _say(f"warning: {workflow} requests end as clarify, because {why}")
    return tasks, Setup(url, state_folder, on, policies, writes_enabled, options.replay)


def _tell(task_id: str, outcome: Outcome | None) -> None:
    _say(f"{task_id} {outcome.workflow} {outcome.action}" if outcome else f"{task_id} not finished")


def _say(line: str) -> None:
    """All that is shown: IDs, actions, counts and fixed text. Never a request's words."""
    print(line, flush=True)


def _open(tasks: Sequence[Received], state_folder: Path) -> Sequence[Received]:
    """The requests with no last outcome, oldest first. One that cannot be read is left to the loop."""

    def to_do(task: Received) -> bool:
        try:
            return is_open(state_folder, task["task_id"])
        except Exception:
            return False

    return [task for task in by_time(tasks) if to_do(task)]


def _router(url: str, tasks: Sequence[Received]) -> Patient:
    """The run's own reads carry the ID of a request, so that none is counted as nobody's (§7.2). It is the
    first one whose IDs the gateway takes. The others end as `clarify` when their turn comes."""
    for task in tasks:
        with suppress(ScopeRefused):
            gateway = TaskGateway(url, task["task_id"], str(task.get("employee_id")))
            return Patient(gateway.client("router"), time.sleep)
    raise RunStopped("no request in the queue has IDs that can be used")


def _checked(url: str, models: ModelPort) -> Callable[[Received], Received]:
    """Each request in a gateway of its own, so that no two share what M9 found."""

    def checked(task: Received) -> Received:
        gateway = TaskGateway(url, task["task_id"], str(task.get("employee_id")), models=models)
        return gateway.checked_request(task)

    return checked


def _queue(url: str) -> Received:
    """The one read of the run that has no task ID to send (§7.2)."""
    try:
        return tried(partial(read_queue, url), time.sleep)
    except ServiceFailure as failed:  # its text is a route and a status
        raise RunStopped(f"the service is not ready: {failed}") from None


def _writes_enabled(settings: Mapping[str, str]) -> bool:
    """The kill switch (§5.6). A value that is not understood stops the run: a guess could write."""
    match settings.get("ASSISTANT_WRITES_ENABLED", "").strip().lower():
        case "" | "true" | "1" | "yes":
            return True
        case "false" | "0" | "no":
            return False
    raise RunStopped("ASSISTANT_WRITES_ENABLED is neither true nor false")


def _failed(code: int, why: str) -> int:
    print(f"assistant: {why}", file=sys.stderr, flush=True)
    return code
