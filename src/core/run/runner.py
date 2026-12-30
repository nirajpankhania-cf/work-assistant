"""One run over the whole queue (ARCHITECTURE.md §8.3): each request once, and an outcome for every one.

The runner works no request itself. `work` does, in a process that can be stopped. What a stopped request
left behind is read from the journal, which says what the outside world was told (§4.1 rule 9).
"""

from collections.abc import Callable, Sequence
from contextlib import closing, suppress
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from core.agents.router import nearest_workflow
from core.contracts import Outcome
from core.journal import RunJournal, Start, StoredOutcome, open_journal
from core.report.outcome import nothing_done
from core.run.queue import Received, by_time, has_a_cut
from core.run.worker import RunStopped

# Works one request, as this attempt, for at most so many seconds. None: it raised, it took its process down
# or it was stopped. Either way nothing of it is still running.
Work = Callable[[Received, int, float], Outcome | None]


# Then `still_up` looks at the service and the readers, and raises RunStopped when they are down (X2).
OUTAGES_IN_A_ROW = 5
# Starts that ended with no outcome. One request may not end run after run (§8.3).
CRASHES = 2
ANOTHER_RUN = "another run is at work on this state folder"


@dataclass(frozen=True, slots=True)
class Limits:
    request_seconds: float
    run_seconds: float


def run_queue(
    tasks: Sequence[Received],
    work: Work,
    state_folder: Path,
    limits: Limits,
    *,
    journal: RunJournal,
    now: Callable[[], datetime],
    clock: Callable[[], float],
    keep: Callable[[Sequence[Outcome]], None],
    fresh: Callable[[Sequence[Outcome]], Sequence[Outcome]],
    tell: Callable[[str, Outcome | None], None],
    still_up: Callable[[], None],
) -> Sequence[Outcome]:
    """An outcome for every request, in queue order. `keep` stores them. `fresh` rereads each receipt.
    `journal` holds the lease of this run, which a clock that every process shares keeps alive."""
    end = clock() + limits.run_seconds
    found: dict[str, Outcome | None] = {}

    def every() -> tuple[Outcome, ...]:
        return tuple(found.get(task["task_id"]) or _unfinished(task) for task in tasks)

    def store(outcomes: Sequence[Outcome]) -> None:
        """The file belongs to the run that holds the lease, and so does the next request."""
        if not journal.holds_lease():
            raise RunStopped(ANOTHER_RUN)
        keep(outcomes)

    for task in tasks:
        with suppress(Exception):  # the loop below meets the same row, and deals with it there
            found[task["task_id"]] = held_outcome(state_folder, task["task_id"])
    store(every())
    outages = 0  # in a row, among the requests that this run worked
    for task in by_time(tasks):
        task_id, left = task["task_id"], end - clock()
        start, outcome = None, None
        # Whatever is raised, by the journal say, costs this request its outcome and not the run.
        try:
            start = journal.start_task(task_id) if left > 0 else None
            if start is None:  # it has its last outcome, or the run has no time left for it
                outcome = held_outcome(state_folder, task_id)
            else:
                outcome = _worked(task, start, work, state_folder, limits, left)
        except RunStopped:
            raise
        except Exception:
            outcome = None
        found[task_id] = outcome or found.get(task_id)
        tell(task_id, outcome)
        with suppress(OSError):  # the journal has the outcome, and the last file of the run is still to come
            store(every())
        if start is None:
            continue
        outages = outages + 1 if _was_an_outage(state_folder, task, start.attempt) else 0
        if outages == OUTAGES_IN_A_ROW:
            still_up()
            outages = 0
    in_time = clock() < end
    last = fresh(every())
    store(last)
    if in_time:
        with suppress(Exception):  # the file is complete, and a lease nobody lets go runs out by itself
            journal.release(now(), finished=True)
    return last


def _was_an_outage(state_folder: Path, task: Received, attempt: int) -> bool:
    """Also a request that was stopped, because a call that hangs reports no failure. A wrong yes costs one
    check, and the run goes on."""
    try:
        with closing(open_journal(state_folder)) as journal:
            stored = journal.reader().outcome_for(task["task_id"])
    except Exception:  # a journal that cannot be read
        return True
    if stored is None or stored.retryable:
        return True
    if attempt > 1 and stored.outcome.action == "clarify":  # the journal no longer says why it ended
        return True
    # A read that timed out leaves this too, in the workflow that the Router read.
    kind = stored.outcome.workflow
    nothing = [nothing_done(task["task_id"], kind, is_secret_cut=cut) for cut in (False, True)]
    return stored.outcome in nothing


def _worked(
    task: Received, start: Start, work: Work, state_folder: Path, limits: Limits, left: float
) -> Outcome | None:
    task_id = task["task_id"]

    def work_it(seconds: float) -> Outcome | None:
        return work(task, start.attempt, seconds) or _saved(state_folder, task_id, start.attempt)

    if start.crashes >= CRASHES and not _may_have_written(state_folder, task_id):
        return _closed(state_folder, task)
    outcome = work_it(min(limits.request_seconds, left))
    if outcome is None and _may_have_written(state_folder, task_id):
        # Worked again from where it stopped. The write boundary finds the intent and only looks (D-07).
        return work_it(limits.request_seconds)
    if outcome is None and left >= limits.request_seconds:
        return _closed(state_folder, task)
    return outcome


def _saved(state_folder: Path, task_id: str, attempt: int) -> Outcome | None:
    """What this attempt left in the journal. In a second one, an outcome to try again is the first one's."""
    with closing(open_journal(state_folder)) as journal:
        stored = journal.reader().outcome_for(task_id)
    return None if stored is None or (attempt > 1 and stored.retryable) else stored.outcome


def _may_have_written(state_folder: Path, task_id: str) -> bool:
    with closing(open_journal(state_folder)) as journal:
        return journal.reader().write_intent_for(task_id) is not None


def _unfinished(task: Received) -> Outcome:
    nearest = nearest_workflow(str(task.get("utterance", "")))
    return nothing_done(task["task_id"], nearest, is_secret_cut=has_a_cut(task))


def is_open(state_folder: Path, task_id: str) -> bool:
    """It has no outcome, or one that an outage left and that may be tried again."""
    with closing(open_journal(state_folder)) as journal:
        stored = journal.reader().outcome_for(task_id)
    return stored is None or stored.retryable


def held_outcome(state_folder: Path, task_id: str) -> Outcome | None:
    """The outcome in the journal, also one that may be tried again: the table takes one row for each task."""
    with closing(open_journal(state_folder)) as journal:
        stored = journal.reader().outcome_for(task_id)
    return stored.outcome if stored else None


def _closed(state_folder: Path, task: Received) -> Outcome:
    """Ends a request that was stopped before any write. Fixed words, so there is nothing to scan."""
    outcome = _unfinished(task)
    with closing(open_journal(state_folder)) as journal:
        journal.for_drafts().record_outcome(StoredOutcome(outcome=outcome, final=True, retryable=False))
    return outcome
