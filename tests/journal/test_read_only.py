"""The journal of a finished run, opened by something that may only read it."""

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from core.journal import JOURNAL_FILE, JournalUnread, only_reading, open_journal

NOON = datetime(2031, 3, 4, 12, tzinfo=UTC)


def _worked(state_folder: Path) -> None:
    journal = open_journal(state_folder)
    run = journal.for_run("run-1")
    run.take_lease(NOON, timedelta(minutes=1))
    run.start_task("T-1")
    run.start_task("T-1")
    run.start_task("T-2")
    run.release(NOON + timedelta(minutes=5), finished=True)
    journal.close()


def test_only_reading_names_each_started_task_with_its_starts(tmp_path: Path) -> None:
    _worked(tmp_path)

    with only_reading(tmp_path) as journal:
        assert journal.started_tasks() == {"T-1": 2, "T-2": 1}


def test_only_reading_names_when_each_run_started_and_finished(tmp_path: Path) -> None:
    _worked(tmp_path)

    with only_reading(tmp_path) as journal:
        assert journal.runs() == ((NOON, NOON + timedelta(minutes=5)),)


def test_run_that_was_stopped_has_no_finish_time(tmp_path: Path) -> None:
    journal = open_journal(tmp_path)
    journal.for_run("run-1").take_lease(NOON, timedelta(minutes=1))
    journal.close()

    with only_reading(tmp_path) as reader:
        assert reader.runs() == ((NOON, None),)


def test_last_beat_is_the_heartbeat_of_the_run_that_holds_the_lease(tmp_path: Path) -> None:
    journal = open_journal(tmp_path)
    journal.for_run("run-1").take_lease(NOON, timedelta(minutes=1))
    journal.close()

    with only_reading(tmp_path) as reader:
        assert reader.last_beat() == NOON


def test_last_beat_of_a_run_that_beat_again_is_the_later_time(tmp_path: Path) -> None:
    lasts, later = timedelta(minutes=1), NOON + timedelta(minutes=5)
    journal = open_journal(tmp_path)
    run = journal.for_run("run-1")
    run.take_lease(NOON, lasts)
    run.beat(later, lasts)
    journal.close()

    with only_reading(tmp_path) as reader:
        assert reader.last_beat() == later


def test_last_beat_is_none_when_the_run_let_go_of_the_lease(tmp_path: Path) -> None:
    _worked(tmp_path)

    with only_reading(tmp_path) as reader:
        assert reader.last_beat() is None


def test_only_reading_leaves_the_file_as_it_was(tmp_path: Path) -> None:
    _worked(tmp_path)
    before = (tmp_path / JOURNAL_FILE).read_bytes()

    with only_reading(tmp_path) as journal:
        journal.started_tasks()

    assert [(p.name, p.read_bytes()) for p in tmp_path.iterdir()] == [(JOURNAL_FILE, before)]


def test_only_reading_refuses_a_write(tmp_path: Path) -> None:
    _worked(tmp_path)

    with only_reading(tmp_path) as journal, pytest.raises(sqlite3.OperationalError):
        journal._connection.execute("DELETE FROM runs")


def test_only_reading_where_no_run_was_creates_nothing(tmp_path: Path) -> None:
    with pytest.raises(JournalUnread), only_reading(tmp_path):
        pass

    assert list(tmp_path.iterdir()) == []


def test_only_reading_a_file_that_is_no_journal_says_so(tmp_path: Path) -> None:
    (tmp_path / JOURNAL_FILE).write_text("not a database, and long enough to be looked at", "utf-8")

    with pytest.raises(JournalUnread), only_reading(tmp_path) as journal:
        journal.started_tasks()
