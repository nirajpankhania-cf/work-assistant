"""`assistant show`, called in this process on the folder that a run left."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from assistant.cli import main
from core.journal import StoredOutcome, open_journal
from core.report.outcome import nothing_done
from tests.graph.test_export import TASK, _timesheet

NOON = datetime(2031, 3, 4, 12, tzinfo=UTC)


@pytest.fixture
def worked(tmp_path: Path) -> Path:
    state = tmp_path / "out" / "state"
    state.mkdir(parents=True)
    journal = open_journal(state)
    run = journal.for_run("run-1")
    run.take_lease(NOON, timedelta(minutes=1))
    run.start_task(TASK)
    journal.close()
    _timesheet(state)
    return tmp_path / "out"


def test_show_writes_one_page_with_the_requests_of_the_run(worked: Path) -> None:
    assert main(["show", "--out", str(worked)]) == 0

    assert {path.name for path in worked.iterdir()} == {"state", "show.html"}
    assert f'<article id="{TASK}">' in (worked / "show.html").read_text(encoding="utf-8")


# ---------- how often a request was started ----------
def _starts_again(state: Path) -> None:
    """What `assistant run` does with each request of its queue when it is given the folder again."""
    journal = open_journal(state)
    run = journal.for_run("run-2")
    run.take_lease(NOON + timedelta(hours=1), timedelta(minutes=1))
    run.start_task(TASK)
    journal.close()


def _ends(state: Path, *, retryable: bool) -> None:
    journal = open_journal(state)
    outcome = nothing_done(TASK, "timesheet")
    journal.for_drafts().record_outcome(
        StoredOutcome(outcome=outcome, final=not retryable, retryable=retryable)
    )
    journal.close()


def _is_replayed(worked: Path) -> bool:
    main(["show", "--out", str(worked)])
    text = (worked / "show.html").read_text(encoding="utf-8")
    assert ('<ol class="steps">' in text) != ("started more than once" in text)
    return '<ol class="steps">' in text


def test_show_replays_a_request_that_was_killed_and_not_resumed(worked: Path) -> None:
    assert _is_replayed(worked)


def test_show_does_not_replay_a_request_that_was_killed_and_resumed(worked: Path) -> None:
    _starts_again(worked / "state")

    assert not _is_replayed(worked)


def test_show_does_not_replay_a_request_that_ended_unfinished_and_was_run_again(worked: Path) -> None:
    _ends(worked / "state", retryable=True)
    _starts_again(worked / "state")

    assert not _is_replayed(worked)


def test_show_replays_a_finished_request_that_was_given_again(worked: Path) -> None:
    """The run finds the outcome and does no work, so nothing was added to its story."""
    _ends(worked / "state", retryable=False)
    _starts_again(worked / "state")

    assert _is_replayed(worked)


def test_show_changes_nothing_that_the_run_left(worked: Path) -> None:
    left = {path: path.read_bytes() for path in (worked / "state").iterdir()}

    main(["show", "--out", str(worked)])

    assert {path: path.read_bytes() for path in (worked / "state").iterdir()} == left


def test_show_of_a_folder_with_no_run_says_so_and_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = main(["show", "--out", str(tmp_path)])

    assert (exit_code, "no journal of a run" in capsys.readouterr().err) == (2, True)
    assert list(tmp_path.iterdir()) == []


def test_page_with_the_words_of_employees_is_never_committed() -> None:
    ignored = Path(__file__).resolve().parents[2].joinpath(".gitignore").read_text(encoding="utf-8")

    assert "show.html" in ignored.splitlines()
