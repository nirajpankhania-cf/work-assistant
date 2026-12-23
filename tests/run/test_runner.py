"""The run over the whole queue, with a stand-in for the process that works one request."""

import sqlite3
from collections.abc import Callable, Sequence
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from core.contracts import Outcome
from core.journal import JOURNAL_FILE, Journal, StoredOutcome, open_journal
from core.report.outcome import nothing_done
from core.run import runner
from core.run.queue import Received
from core.run.runner import Limits, run_queue
from core.run.worker import RunStopped
from tests.journal import rows

LATE = {"task_id": "T-late", "received_at": "2031-03-07T10:00:00Z", "utterance": "Book me a flight"}
EARLY = {"task_id": "T-early", "received_at": "2031-03-07T09:00:00Z", "utterance": "I need access"}
QUEUE = (LATE, EARLY)
NOW, LASTS = datetime(2031, 3, 7, 11, tzinfo=UTC), timedelta(seconds=10)
LIMITS = Limits(request_seconds=60, run_seconds=600)


def _done(task_id: str) -> Outcome:
    return nothing_done(task_id, "it").model_copy(
        update={"action": "no_action", "workflow_state": "no_request"}
    )


class Worker:
    """Gives each request the next of its answers, or None as for a request that was stopped."""

    def __init__(self, answers: dict[str, list[Outcome | None]], takes: float = 0) -> None:
        self._answers, self._takes, self.now = answers, takes, 0.0
        self.asked: list[tuple[str, float]] = []
        self.attempts: list[int] = []

    def __call__(self, task: Received, attempt: int, seconds: float) -> Outcome | None:
        self.asked.append((task["task_id"], seconds))
        self.attempts.append(attempt)
        self.now += self._takes
        return self._answers[task["task_id"]].pop(0)


def _both() -> dict[str, list[Outcome | None]]:
    return {task["task_id"]: [_done(task["task_id"])] for task in QUEUE}


def _run(
    worker: Worker,
    folder: Path,
    limits: Limits = LIMITS,
    queue: Sequence[Received] = QUEUE,
    lease: Path | None = None,
    **given: Any,
) -> Sequence[Outcome]:
    """One run with a lease of its own. `lease`: the folder of its journal, when that is another one."""
    defaults: dict[str, Any] = {
        "clock": lambda: worker.now,
        "keep": lambda _: None,
        "fresh": lambda outcomes: outcomes,
        "tell": lambda _id, _outcome: None,
        "still_up": lambda: None,
    }
    with closing(open_journal(lease or folder)) as opened:
        journal = opened.for_run(uuid4().hex)
        assert journal.take_lease(NOW, LASTS) is None
        try:
            return run_queue(
                queue, worker, folder, limits, journal=journal, now=lambda: NOW, **{**defaults, **given}
            )
        finally:
            journal.release(NOW)


# ---------- one outcome for each request ----------
def test_run_queue_gives_one_outcome_for_each_request_in_queue_order(tmp_path: Path) -> None:
    found = _run(Worker(_both()), tmp_path)

    assert found == (_done("T-late"), _done("T-early"))


def test_run_queue_works_the_oldest_request_first(tmp_path: Path) -> None:
    worker = Worker(_both())

    _run(worker, tmp_path)

    assert [task_id for task_id, _ in worker.asked] == ["T-early", "T-late"]


def test_run_queue_request_with_no_outcome_is_a_clarify_of_its_nearest_workflow(tmp_path: Path) -> None:
    worker = Worker({"T-early": [_done("T-early")], "T-late": [None]})

    found = _run(worker, tmp_path)

    assert found == (nothing_done("T-late", "travel"), _done("T-early"))


def _journal(folder: Path, write: Callable[[Journal], object]) -> None:
    with closing(open_journal(folder)) as journal:
        write(journal)


def _stored(folder: Path, task_id: str) -> StoredOutcome | None:
    with closing(open_journal(folder)) as journal:
        return journal.reader().outcome_for(task_id)


def _save(outcome: Outcome) -> Callable[[Journal], None]:
    row = StoredOutcome(outcome=outcome, final=True, retryable=False)
    return lambda journal: journal.for_drafts().record_outcome(row)


# ---------- what the journal already holds ----------
def test_run_queue_request_with_a_journaled_outcome_is_not_worked_again(tmp_path: Path) -> None:
    _journal(tmp_path, _save(_done("T-early")))
    worker = Worker({"T-late": [_done("T-late")]})

    found = _run(worker, tmp_path)

    assert found == (_done("T-late"), _done("T-early"))


def test_run_queue_first_file_holds_what_an_earlier_run_finished(tmp_path: Path) -> None:
    # A rerun that is stopped at once must not leave a poorer file than the one it found.
    _journal(tmp_path, _save(_done("T-late")))
    kept = Kept()

    _run(Worker({"T-early": [_done("T-early")]}), tmp_path, keep=kept)

    assert kept.versions[0] == (_done("T-late"), nothing_done("T-early", "it"))


def _outage(task_id: str) -> Outcome:
    message = "The service is down. " * 7
    return nothing_done(task_id, "it").model_copy(update={"employee_message": message})


def _save_outage(task_id: str) -> Callable[[Journal], None]:
    row = StoredOutcome(outcome=_outage(task_id), final=False, retryable=True)
    return lambda journal: journal.for_drafts().record_outcome(row)


def test_run_queue_request_that_an_outage_ended_is_worked_as_its_second_attempt(tmp_path: Path) -> None:
    _journal(tmp_path, _save_outage("T-early"))
    worker = Worker(_both())

    found = _run(worker, tmp_path)

    assert (found, worker.attempts) == ((_done("T-late"), _done("T-early")), [2, 1])


def test_run_queue_second_try_that_is_stopped_is_closed_for_good(tmp_path: Path) -> None:
    _journal(tmp_path, _save_outage("T-early"))

    _run(Worker({"T-early": [None], "T-late": [_done("T-late")]}), tmp_path)

    closed = StoredOutcome(outcome=nothing_done("T-early", "it"), final=True, retryable=False)
    assert _stored(tmp_path, "T-early") == closed


@pytest.mark.parametrize(("save", "still_open"), [(_save_outage("T-1"), True), (_save(_done("T-1")), False)])
def test_is_open_until_the_last_outcome(
    tmp_path: Path, save: Callable[[Journal], None], still_open: bool
) -> None:
    _journal(tmp_path, save)

    assert runner.is_open(tmp_path, "T-1") is still_open


# ---------- a request that was stopped ----------
def test_run_queue_stopped_request_that_wrote_nothing_is_closed_in_the_journal(tmp_path: Path) -> None:
    _run(Worker({"T-early": [_done("T-early")], "T-late": [None]}), tmp_path)

    closed = StoredOutcome(outcome=nothing_done("T-late", "travel"), final=True, retryable=False)
    assert _stored(tmp_path, "T-late") == closed


def test_run_queue_request_stopped_after_it_saved_its_outcome_keeps_it(tmp_path: Path) -> None:
    class SavesThenStops(Worker):
        def __call__(self, task: Received, attempt: int, seconds: float) -> Outcome | None:
            _journal(tmp_path, _save(_done(task["task_id"])))
            return None

    assert _run(SavesThenStops({}), tmp_path) == (_done("T-late"), _done("T-early"))


def _crashed_twice(folder: Path, task_id: str) -> None:
    """Two runs started the request, and neither lived to give it an outcome."""
    for run_id in ("dead-1", "dead-2"):

        def start(journal: Journal, run_id: str = run_id) -> None:
            run = journal.for_run(run_id)
            run.take_lease(NOW, LASTS)
            run.start_task(task_id)
            run.release(NOW)

        _journal(folder, start)


def test_run_queue_request_that_ended_two_runs_is_closed_and_not_worked(tmp_path: Path) -> None:
    _crashed_twice(tmp_path, "T-early")
    worker = Worker({"T-late": [_done("T-late")]})

    _run(worker, tmp_path)

    closed = StoredOutcome(outcome=nothing_done("T-early", "it"), final=True, retryable=False)
    assert (_stored(tmp_path, "T-early"), len(worker.asked)) == (closed, 1)


def test_run_queue_request_that_ended_two_runs_after_its_write_intent_is_looked_up(tmp_path: Path) -> None:
    [task] = queue = _with_an_intent(tmp_path)
    _crashed_twice(tmp_path, task["task_id"])

    found = _run(Worker({task["task_id"]: [_done(task["task_id"])]}), tmp_path, queue=queue)

    assert found == (_done(task["task_id"]),)


def _with_an_intent(folder: Path) -> tuple[Received, ...]:
    """The queue of the one request that the journal rows are about, stopped after its write intent."""

    def write(journal: Journal) -> None:
        journal.for_drafts().record_sealed_draft(rows.SEALED)
        journal.for_liaison().record_confirmation(rows.CONFIRMATION)
        journal.for_submitter().record_write_intent(rows.INTENT)

    _journal(folder, write)
    return ({**EARLY, "task_id": rows.INTENT.task_id},)


def test_run_queue_request_stopped_after_its_write_intent_is_worked_once_more(tmp_path: Path) -> None:
    # The write may have landed. The second go finds the intent, looks the write up and sends nothing (§5.5).
    [task] = queue = _with_an_intent(tmp_path)
    worker = Worker({task["task_id"]: [None, _done(task["task_id"])]})

    assert _run(worker, tmp_path, queue=queue) == (_done(task["task_id"]),)


def test_run_queue_request_stopped_twice_after_its_write_intent_is_not_closed(tmp_path: Path) -> None:
    [task] = queue = _with_an_intent(tmp_path)

    _run(Worker({task["task_id"]: [None, None]}), tmp_path, queue=queue)

    assert _stored(tmp_path, task["task_id"]) is None  # the next run looks the write up again


# ---------- the time limits ----------
def test_run_queue_request_gets_no_more_seconds_than_the_run_has_left(tmp_path: Path) -> None:
    worker = Worker(_both(), takes=50)

    _run(worker, tmp_path, Limits(request_seconds=60, run_seconds=70))

    assert worker.asked == [("T-early", 60), ("T-late", 20)]


def test_run_queue_request_after_the_run_limit_is_not_worked(tmp_path: Path) -> None:
    worker = Worker({"T-early": [_done("T-early")]}, takes=70)

    found = _run(worker, tmp_path, Limits(request_seconds=80, run_seconds=70))

    assert found == (nothing_done("T-late", "travel"), _done("T-early"))


def test_run_queue_request_stopped_by_the_run_limit_is_not_closed(tmp_path: Path) -> None:
    worker = Worker({"T-early": [_done("T-early")], "T-late": [None]}, takes=50)

    _run(worker, tmp_path, Limits(request_seconds=60, run_seconds=70))

    assert _stored(tmp_path, "T-late") is None  # it had less than its own limit, so the next run goes on


# ---------- the output file ----------
class Kept:
    """The output folder. It keeps every version of the file. `full_at` are the writes that find no space."""

    def __init__(self, *full_at: int) -> None:
        self.versions, self._full_at, self._writes = list[Sequence[Outcome]](), full_at, 0

    def __call__(self, outcomes: Sequence[Outcome]) -> None:
        self._writes += 1
        if self._writes in self._full_at:
            raise OSError("no space left")
        self.versions.append(outcomes)


def test_run_queue_keeps_a_complete_file_before_and_after_each_request(tmp_path: Path) -> None:
    late, early, kept = nothing_done("T-late", "travel"), nothing_done("T-early", "it"), Kept()

    _run(Worker(_both()), tmp_path, keep=kept)

    assert kept.versions[:3] == [(late, early), (late, _done("T-early")), (_done("T-late"), _done("T-early"))]


def test_run_queue_file_that_cannot_be_kept_in_the_middle_does_not_stop_the_run(tmp_path: Path) -> None:
    found = _run(Worker(_both()), tmp_path, keep=Kept(2))

    assert found == (_done("T-late"), _done("T-early"))


def test_run_queue_last_file_holds_the_state_read_at_the_end(tmp_path: Path) -> None:
    def approved(outcomes: Sequence[Outcome]) -> Sequence[Outcome]:
        return [each.model_copy(update={"workflow_state": "approved"}) for each in outcomes]

    kept = Kept()

    _run(Worker(_both()), tmp_path, keep=kept, fresh=approved)

    assert [each.workflow_state for each in kept.versions[-1]] == ["approved", "approved"]


# ---------- what is told ----------
def test_run_queue_tells_each_request_as_it_ends(tmp_path: Path) -> None:
    told: list[tuple[str, Outcome | None]] = []

    worker = Worker({"T-early": [_done("T-early")]}, takes=70)
    _run(worker, tmp_path, Limits(80, 70), tell=lambda task_id, outcome: told.append((task_id, outcome)))

    assert told == [("T-early", _done("T-early")), ("T-late", None)]


# ---------- an outage ----------
def _down() -> None:
    raise RunStopped("the service is not ready")


def _six(folder: Path) -> tuple[Worker, tuple[Received, ...]]:
    """Six requests, each of which ends as an outage does: a `clarify` that may be tried again."""

    class Outage(Worker):
        def __call__(self, task: Received, attempt: int, seconds: float) -> Outcome | None:
            self.asked.append((task["task_id"], seconds))
            self.attempts.append(attempt)
            outcome = _outage(task["task_id"])
            row = StoredOutcome(outcome=outcome, final=attempt > 1, retryable=attempt == 1)
            _journal(folder, lambda journal: journal.for_drafts().record_outcome(row))
            return outcome

    return Outage({}), tuple({**EARLY, "task_id": f"T-{number}"} for number in range(6))


def test_run_queue_five_outages_in_a_row_with_the_service_down_stops_the_run(tmp_path: Path) -> None:
    worker, queue = _six(tmp_path)

    with pytest.raises(RunStopped):
        _run(worker, tmp_path, queue=queue, still_up=_down)

    assert len(worker.asked) == 5  # the sixth stays open for the next run


def test_run_queue_five_stopped_requests_in_a_row_with_the_service_down_stops_the_run(tmp_path: Path) -> None:
    # A model that hangs gives no failure to read. Each request takes its whole limit and is stopped.
    _, queue = _six(tmp_path)
    worker = Worker({task["task_id"]: [None] for task in queue})

    with pytest.raises(RunStopped):
        _run(worker, tmp_path, queue=queue, still_up=_down)

    assert len(worker.asked) == 5


def test_run_queue_five_timed_out_requests_in_a_row_with_the_service_down_stops_the_run(
    tmp_path: Path,
) -> None:
    class TimesOut(Worker):
        """A read that timed out ends as nothing done and final, in the workflow that the Router read."""

        def __call__(self, task: Received, attempt: int, seconds: float) -> Outcome | None:
            self.asked.append((task["task_id"], seconds))
            outcome = nothing_done(task["task_id"], "travel")  # its words alone say `it`
            _journal(tmp_path, _save(outcome))
            return outcome

    _, queue = _six(tmp_path)
    worker = TimesOut({})

    with pytest.raises(RunStopped):
        _run(worker, tmp_path, queue=queue, still_up=_down)

    assert len(worker.asked) == 5


def test_run_queue_five_failed_second_tries_in_a_row_with_the_service_down_stops_the_run(
    tmp_path: Path,
) -> None:
    # A second try is the last one, so the sixth request would lose it for nothing.
    worker, queue = _six(tmp_path)
    _run(worker, tmp_path, queue=queue)

    with pytest.raises(RunStopped):
        _run(worker, tmp_path, queue=queue, still_up=_down)

    assert worker.attempts == [1] * 6 + [2] * 5


def test_run_queue_failed_requests_of_an_earlier_run_are_not_counted(tmp_path: Path) -> None:
    worker, queue = _six(tmp_path)
    for task in queue[:5]:
        _journal(tmp_path, _save(nothing_done(task["task_id"], "it")))

    found = _run(worker, tmp_path, queue=queue, still_up=_down)

    assert len(found) == 6


# ---------- a journal that fails ----------
def test_run_queue_journal_that_cannot_be_read_leaves_a_complete_file(tmp_path: Path) -> None:
    (tmp_path / "journal.sqlite").write_text("not a database", encoding="utf-8")

    found = _run(Worker({}), tmp_path, lease=tmp_path / "lease")

    assert found == (nothing_done("T-late", "travel"), nothing_done("T-early", "it"))


# ---------- a finished run ----------
def _finished(folder: Path) -> list[bool]:
    with closing(sqlite3.connect(folder / JOURNAL_FILE)) as db:
        return [when is not None for (when,) in db.execute("SELECT last_finished FROM runs")]


def test_run_queue_whole_queue_worked_is_a_finished_run(tmp_path: Path) -> None:
    _run(Worker(_both()), tmp_path)

    assert _finished(tmp_path) == [True]


def test_run_queue_run_cut_short_by_its_limit_is_not_a_finished_run(tmp_path: Path) -> None:
    _run(Worker({"T-early": [_done("T-early")]}, takes=70), tmp_path, Limits(80, 70))

    assert _finished(tmp_path) == [False]


# ---------- the lease ----------
def test_run_queue_run_that_lost_its_lease_stops_and_leaves_the_file_to_the_other(tmp_path: Path) -> None:
    class LosesTheLease(Worker):
        def __call__(self, task: Received, attempt: int, seconds: float) -> Outcome | None:
            later = NOW + 2 * LASTS
            _journal(tmp_path, lambda journal: journal.for_run("another").take_lease(later, LASTS))
            return super().__call__(task, attempt, seconds)

    worker, kept = LosesTheLease(_both()), Kept()

    with pytest.raises(RunStopped, match="another run"):
        _run(worker, tmp_path, keep=kept)

    assert (len(worker.asked), len(kept.versions)) == (1, 1)


def test_run_queue_run_that_cannot_go_on_stops_there(tmp_path: Path) -> None:
    class Stops(Worker):
        def __call__(self, task: Received, attempt: int, seconds: float) -> Outcome | None:
            raise RunStopped("no reply recorded")

    with pytest.raises(RunStopped):
        _run(Stops({}), tmp_path)
