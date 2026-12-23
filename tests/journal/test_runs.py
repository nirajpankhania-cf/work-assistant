"""What a run keeps in the journal (§8.3): the lease, how often each task was started, and the second outcome
of a task that an outage stopped."""

import sqlite3
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from core.journal import (
    JOURNAL_FILE,
    Journal,
    JournalRefused,
    LeaseLost,
    RunJournal,
    Start,
    StoredOutcome,
    open_journal,
)
from tests.journal.rows import OUTCOME, TASK

NOW = datetime(2031, 3, 7, 9, 0, tzinfo=UTC)
LASTS = timedelta(seconds=10)
OUTAGE = StoredOutcome(outcome=OUTCOME.outcome, final=False, retryable=True)
LAST = StoredOutcome(outcome=OUTCOME.outcome, final=True, retryable=False)


def _after(seconds: float) -> datetime:
    return NOW + timedelta(seconds=seconds)


@pytest.fixture
def run(journal: Journal) -> RunJournal:
    """The handle of a run that holds the lease."""
    handle = journal.for_run("run-1")
    handle.take_lease(NOW, LASTS)
    return handle


@pytest.fixture
def other(state_folder: Path, run: RunJournal) -> Iterator[RunJournal]:
    """A second process on the same state folder."""
    with closing(open_journal(state_folder)) as second:
        yield second.for_run("run-2")


# ---------- the lease ----------
def test_take_lease_of_a_folder_nobody_holds_gives_the_lease(journal: Journal) -> None:
    assert journal.for_run("run-1").take_lease(NOW, LASTS) is None


def test_take_lease_while_another_run_holds_it_names_its_last_heartbeat(other: RunJournal) -> None:
    held = other.take_lease(_after(9.9), LASTS)

    assert held == NOW


def test_take_lease_whose_time_has_passed_gives_the_lease(other: RunJournal) -> None:
    assert other.take_lease(_after(10), LASTS) is None


def test_take_lease_kept_alive_by_a_heartbeat_is_refused(run: RunJournal, other: RunJournal) -> None:
    run.beat(_after(8), LASTS)

    assert other.take_lease(_after(12), LASTS) == _after(8)


def test_take_lease_released_by_its_run_gives_the_lease_at_once(run: RunJournal, other: RunJournal) -> None:
    run.release(_after(1))

    assert other.take_lease(_after(1), LASTS) is None


def test_take_lease_with_a_heartbeat_far_ahead_of_this_clock_gives_the_lease(
    run: RunJournal, other: RunJournal
) -> None:
    # The folder came from a machine whose clock is an hour ahead. That run is dead: nobody waits an hour.
    run.beat(_after(3600), LASTS)

    assert other.take_lease(NOW, LASTS) is None


def test_beat_of_a_run_whose_lease_was_taken_says_it_is_lost(run: RunJournal, other: RunJournal) -> None:
    other.take_lease(_after(10), LASTS)

    assert run.beat(_after(11), LASTS) is False


def test_beat_after_its_time_has_passed_keeps_a_lease_nobody_took(run: RunJournal) -> None:
    assert run.beat(_after(60), LASTS) is True


def test_release_by_a_run_that_lost_the_lease_leaves_the_new_holder(
    run: RunJournal, other: RunJournal
) -> None:
    other.take_lease(_after(10), LASTS)

    run.release(_after(11))

    assert other.beat(_after(11), LASTS) is True


# ---------- the starts of a task ----------
def test_start_task_for_the_first_time_is_attempt_one(run: RunJournal) -> None:
    assert run.start_task(TASK) == Start(attempt=1, crashes=0)


def test_start_task_again_with_no_outcome_counts_a_crash(run: RunJournal) -> None:
    run.start_task(TASK)

    assert run.start_task(TASK) == Start(attempt=1, crashes=1)


def test_start_task_with_a_final_outcome_does_not_start_it(run: RunJournal, journal: Journal) -> None:
    run.start_task(TASK)
    journal.for_drafts().record_outcome(LAST)

    assert run.start_task(TASK) is None


def test_start_task_stopped_by_an_outage_is_a_new_attempt(run: RunJournal, journal: Journal) -> None:
    run.start_task(TASK)
    journal.for_drafts().record_outcome(OUTAGE)

    assert run.start_task(TASK) == Start(attempt=2, crashes=0)


def test_start_task_after_a_crash_in_the_second_attempt_continues_it(
    run: RunJournal, journal: Journal
) -> None:
    run.start_task(TASK)
    journal.for_drafts().record_outcome(OUTAGE)
    run.start_task(TASK)

    assert run.start_task(TASK) == Start(attempt=2, crashes=1)


def test_start_task_stopped_by_an_outage_twice_does_not_start_it(run: RunJournal, journal: Journal) -> None:
    for _ in range(2):
        run.start_task(TASK)
        journal.for_drafts().record_outcome(OUTAGE)

    assert run.start_task(TASK) is None


def test_start_task_by_a_run_that_lost_the_lease_is_refused(run: RunJournal, other: RunJournal) -> None:
    other.take_lease(_after(10), LASTS)

    with pytest.raises(LeaseLost):
        run.start_task(TASK)


# ---------- the second outcome ----------
def test_record_outcome_of_a_new_attempt_takes_the_place_of_the_outage(
    run: RunJournal, journal: Journal
) -> None:
    run.start_task(TASK)
    journal.for_drafts().record_outcome(OUTAGE)
    run.start_task(TASK)

    journal.for_drafts().record_outcome(LAST)

    assert journal.reader().outcome_for(TASK) == LAST


@pytest.mark.parametrize("first", [OUTAGE, LAST], ids=["an outage", "final"])
def test_record_outcome_twice_in_one_attempt_is_refused(
    run: RunJournal, journal: Journal, first: StoredOutcome
) -> None:
    run.start_task(TASK)
    journal.for_drafts().record_outcome(first)

    with pytest.raises(JournalRefused, match="outcomes: unique"):
        journal.for_drafts().record_outcome(LAST)


def test_record_outcome_of_the_second_attempt_is_the_last(run: RunJournal, journal: Journal) -> None:
    for _ in range(2):
        run.start_task(TASK)
        journal.for_drafts().record_outcome(OUTAGE)

    with pytest.raises(JournalRefused, match="outcomes: unique"):
        journal.for_drafts().record_outcome(LAST)


# ---------- the run ----------
def _runs(state_folder: Path) -> list[tuple[str, str | None]]:
    with closing(sqlite3.connect(state_folder / JOURNAL_FILE)) as db:
        return db.execute("SELECT run_id, last_finished FROM runs").fetchall()


def test_release_of_a_finished_run_records_when_it_finished(run: RunJournal, state_folder: Path) -> None:
    run.release(_after(60), finished=True)

    assert _runs(state_folder) == [("run-1", _after(60).isoformat())]


def test_release_of_a_run_that_stopped_part_way_records_no_finish(
    run: RunJournal, state_folder: Path
) -> None:
    run.release(_after(60))

    assert _runs(state_folder) == [("run-1", None)]
