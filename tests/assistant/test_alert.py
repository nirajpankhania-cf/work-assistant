"""The one way an alert leaves (§8.3): a file beside the run folder, and a notification."""

import json
import sys
from pathlib import Path

import pytest

from assistant import alert
from assistant.alert import Alert, all_clear, notify, raise_alert

LATE = Alert("late", "No run in time", "Two runs are missing.")


class Shown:
    """Stands in for the notifications of the machine."""

    def __init__(self, problem: str | None = None) -> None:
        self.problem = problem
        self.seen: list[tuple[str, str]] = []

    def __call__(self, title: str, text: str) -> str | None:
        self.seen.append((title, text))
        return self.problem


@pytest.fixture
def out(tmp_path: Path) -> Path:
    return tmp_path / "runs" / "pilot"  # nothing makes it


def _raise(out: Path, shown: Shown) -> tuple[str, ...]:
    return raise_alert(LATE, out, out / "state", shown)


# ---------- raise_alert ----------
def test_raise_alert_with_no_run_folder_writes_the_file_beside_where_it_would_be(out: Path) -> None:
    said = _raise(out, Shown())

    file = out.parent / "pilot.late.alert.txt"
    assert file.read_text(encoding="utf-8") == "ALERT: No run in time\nTwo runs are missing.\n"
    assert (said, out.exists()) == ((f"alert file: {file}", "alert notification: sent"), False)


def test_raise_alert_shows_the_notification(out: Path) -> None:
    shown = Shown()

    _raise(out, shown)

    assert shown.seen == [("No run in time", "Two runs are missing.")]


def test_raise_alert_whose_file_cannot_be_written_says_so_and_still_notifies(out: Path) -> None:
    out.parent.write_text("a file where the folder should be", encoding="utf-8")
    shown = Shown()

    said = _raise(out, shown)

    assert said == ("alert file: FAILED, it cannot be written", "alert notification: sent")
    assert len(shown.seen) == 1


def test_raise_alert_whose_notification_fails_says_so_and_keeps_the_file(out: Path) -> None:
    said = _raise(out, Shown(problem="it is broken"))

    assert said[1] == "alert notification: FAILED, it is broken"
    assert (out.parent / "pilot.late.alert.txt").is_file()


def test_raise_alert_beside_a_run_folder_inside_the_state_folder_writes_no_file(tmp_path: Path) -> None:
    # A new file there makes the next run take the journal for a lost one, and send nothing (§5.5).
    state = tmp_path / "state"
    state.mkdir()

    said = raise_alert(LATE, state / "out", state, Shown())

    assert (list(state.iterdir()), said[0]) == ([], "alert file: FAILED, it would be in the state folder")


# ---------- all_clear ----------
def test_all_clear_takes_away_the_file_of_its_own_alert_only(out: Path) -> None:
    _raise(out, Shown())
    raise_alert(LATE._replace(name="other"), out, out / "state", Shown())

    said = all_clear("late", out)

    assert [file.name for file in out.parent.iterdir()] == ["pilot.other.alert.txt"]
    assert said == ("the earlier alert is over, so its file is removed",)


def test_all_clear_with_no_alert_before_it_says_nothing(out: Path) -> None:
    assert all_clear("late", out) == ()


def test_all_clear_that_cannot_remove_the_file_says_that_it_is_old(out: Path) -> None:
    file = out.parent / "pilot.late.alert.txt"
    file.mkdir(parents=True)

    assert all_clear("late", out) == (f"warning: this alert is over, but its file cannot be removed: {file}",)


# ---------- notify ----------
def _program(folder: Path, code: str) -> Path:
    """A stand-in for the notification program."""
    path = folder / "program"
    path.write_text(f"#!{sys.executable}\nimport json, sys, time\n{code}\n", encoding="utf-8")
    path.chmod(0o755)
    return path


def test_notify_hands_the_text_over_apart_from_the_script(tmp_path: Path) -> None:
    # osascript runs what follows each -e. After "--" everything is text.
    text = '-e " & (do shell script "id") & "'
    program = _program(tmp_path, f"json.dump(sys.argv[1:], open({str(tmp_path / 'given')!r}, 'w'))")

    problem = notify(program, "A title", text)

    given = json.loads((tmp_path / "given").read_text(encoding="utf-8"))
    assert (problem, given[given.index("--") :]) == (None, ["--", "A title", text])
    assert text not in given[: given.index("--")]


def test_notify_on_a_machine_with_no_such_program_says_so(tmp_path: Path) -> None:
    problem = notify(tmp_path / "missing", "A title", "A text")

    assert problem == "this is not a Mac, or it has no osascript"


@pytest.mark.parametrize("code", ["sys.exit('no')", "time.sleep(60)"], ids=["it fails", "it hangs"])
def test_notify_whose_program_does_not_do_it_says_so(tmp_path: Path, code: str) -> None:
    problem = notify(_program(tmp_path, code), "A title", "A text", seconds=1)

    assert problem == "osascript did not show it"


def test_the_notification_program_of_this_machine_is_out_of_reach_of_a_test() -> None:
    # The guard in tests/conftest.py, or a test of the command would show a real notification.
    assert not alert.OSASCRIPT.exists()
