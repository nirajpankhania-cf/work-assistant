"""`assistant watchdog`, called in this process: its exit codes and its window."""

from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from assistant.cli import main
from core.journal import open_journal


def _finished_two_hours_ago(out: Path) -> None:
    finish = datetime.now(UTC) - timedelta(hours=2)
    with closing(open_journal(out / "state")) as journal:
        run = journal.for_run("run-1")
        run.take_lease(finish - timedelta(minutes=5), timedelta(seconds=10))
        run.release(finish, finished=True)


def test_watchdog_after_a_finish_within_the_day_ends_with_0(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _finished_two_hours_ago(tmp_path / "out")

    exit_code = main(["watchdog", "--out", str(tmp_path / "out")])

    assert (exit_code, capsys.readouterr().out.splitlines()[0]) == (0, "ok: a run finished in the window")


def test_watchdog_with_a_window_that_has_passed_ends_with_3_though_no_notification_can_be_shown(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _finished_two_hours_ago(tmp_path / "out")

    exit_code = main(["watchdog", "--out", str(tmp_path / "out"), "--window-hours", "1.5"])

    said = capsys.readouterr().out.splitlines()
    assert (exit_code, said[0]) == (3, "ALERT: no run finished in time")
    assert said[-1] == "alert notification: FAILED, this is not a Mac, or it has no osascript"


@pytest.mark.parametrize("hours", ["0", "-1", "nan", "inf", "soon", "8785"])
def test_watchdog_with_a_window_that_is_no_time_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], hours: str
) -> None:
    with pytest.raises(SystemExit):
        main(["watchdog", "--out", str(tmp_path), "--window-hours", hours])

    assert "argument --window-hours: not a number of hours up to a year" in capsys.readouterr().err


@pytest.mark.parametrize(
    "told",
    [
        "dies after another run finished in the window raises no alert until the window has passed",
        "set the window to a little more than the time between two runs",
        "run this check more often than runs are due",
    ],
    ids=["what it does not tell", "the window to set", "how often to check"],
)
def test_watchdog_help_names_the_dead_run_it_does_not_tell_of(
    capsys: pytest.CaptureFixture[str], told: str
) -> None:
    with pytest.raises(SystemExit):
        main(["watchdog", "--help"])

    assert told in " ".join(capsys.readouterr().out.split())  # the help breaks its lines to fit the terminal
