"""`assistant watchdog`, called in this process: its exit codes and its window."""

from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from assistant.cli import main
from core.journal import open_journal
from tests.report.asked import FAILED, leave_asks


def _finished(out: Path, hours_ago: float) -> None:
    finish = datetime.now(UTC) - timedelta(hours=hours_ago)
    with closing(open_journal(out / "state")) as journal:
        run = journal.for_run("run-1")
        run.take_lease(finish - timedelta(minutes=5), timedelta(seconds=10))
        run.release(finish, finished=True)


def test_watchdog_after_a_finish_within_the_day_ends_with_0(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _finished(tmp_path / "out", hours_ago=2)

    exit_code = main(["watchdog", "--out", str(tmp_path / "out")])

    assert (exit_code, capsys.readouterr().out.splitlines()[0]) == (0, "ok: a run finished in the window")


def test_watchdog_with_a_window_that_has_passed_ends_with_3_though_no_notification_can_be_shown(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _finished(tmp_path / "out", hours_ago=2)

    exit_code = main(["watchdog", "--out", str(tmp_path / "out"), "--window-hours", "1.5"])

    said = capsys.readouterr().out.splitlines()
    assert (exit_code, said[0]) == (3, "ALERT: Work Assistant: no run finished in time")
    assert "alert notification: FAILED, this is not a Mac, or it has no osascript" in said


def test_watchdog_after_a_finish_within_the_day_ends_with_3_when_too_many_asks_were_affected(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _finished(tmp_path / "out", hours_ago=2)
    leave_asks(tmp_path / "out" / "state", *[FAILED] * 3, started=datetime.now(UTC) - timedelta(hours=2))

    exit_code = main(["watchdog", "--out", str(tmp_path / "out")])

    assert exit_code == 3
    assert (
        "ALERT: Work Assistant: too many model asks needed a fallback or failed"
        in capsys.readouterr().out.splitlines()
    )


@pytest.mark.parametrize(("hours_ago", "code"), [(25.9, 0), (26.1, 3)], ids=["just inside", "just outside"])
def test_watchdog_with_no_window_given_looks_back_26_hours(
    tmp_path: Path, hours_ago: float, code: int
) -> None:
    _finished(tmp_path / "out", hours_ago)

    assert main(["watchdog", "--out", str(tmp_path / "out")]) == code


def test_watchdog_takes_the_state_folder_from_the_same_setting_as_a_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _finished(tmp_path / "elsewhere", hours_ago=2)
    monkeypatch.setenv("ASSISTANT_STATE_DIR", str(tmp_path / "elsewhere" / "state"))

    assert main(["watchdog", "--out", str(tmp_path / "out")]) == 0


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
        "too many of the model asks that started in the window needed a fallback or failed",
    ],
    ids=["what it does not tell", "the window to set", "how often to check", "the asks"],
)
def test_watchdog_help_says_what_raises_an_alert_and_what_does_not(
    capsys: pytest.CaptureFixture[str], told: str
) -> None:
    with pytest.raises(SystemExit):
        main(["watchdog", "--help"])

    assert told in " ".join(capsys.readouterr().out.split())  # the help breaks its lines to fit the terminal
