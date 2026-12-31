"""The watchdog (§8.3): what the journal says of the last run, and an alert when none finished in time."""

import shutil
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from assistant.lease import LASTS
from assistant.watchdog import Seen, State, state_of, watch
from core.journal import JOURNAL_FILE, RunJournal, open_journal
from tests.journal.rows import OUTCOME

NOW = datetime(2031, 3, 7, 9, 0, tzinfo=UTC)
DAY = timedelta(hours=24)


def _ago(hours: float = 0, *, seconds: float = 0) -> datetime:
    return NOW - timedelta(hours=hours, seconds=seconds)


# ---------- state_of ----------


def test_state_of_a_run_that_finished_in_the_window_is_finished() -> None:
    assert state_of(Seen(runs=((_ago(3), _ago(2)),), beat=None), NOW, DAY) is State.FINISHED


def test_state_of_a_journal_with_no_run_is_never() -> None:
    seen = Seen(runs=(), beat=None)

    assert state_of(seen, NOW, DAY) is State.NEVER


def test_state_of_a_run_whose_finish_is_older_than_the_window_is_not_started() -> None:
    seen = Seen(runs=((_ago(26), _ago(25)),), beat=None)

    assert state_of(seen, NOW, DAY) is State.NOT_STARTED


def test_state_of_a_finish_far_ahead_of_this_clock_does_not_count() -> None:
    seen = Seen(runs=((_ago(-300), _ago(-301)),), beat=None)

    assert state_of(seen, NOW, DAY) is State.NOT_STARTED


def test_state_of_a_run_with_no_finish_and_no_lease_is_stopped() -> None:
    seen = Seen(runs=((_ago(50), _ago(49)), (_ago(1), None)), beat=None)

    assert state_of(seen, NOW, DAY) is State.STOPPED


def test_state_of_a_run_whose_heartbeat_is_old_is_dead() -> None:
    seen = Seen(runs=((_ago(1), None),), beat=_ago(seconds=10))

    assert state_of(seen, NOW, DAY) is State.DIED


def test_state_of_a_run_with_a_live_heartbeat_is_running() -> None:
    seen = Seen(runs=((_ago(1), None),), beat=_ago(seconds=2))

    assert state_of(seen, NOW, DAY) is State.RUNNING


def test_state_of_a_live_run_that_started_before_the_window_is_too_long() -> None:
    seen = Seen(runs=((_ago(25), None),), beat=_ago(seconds=2))

    assert state_of(seen, NOW, DAY) is State.TOO_LONG


def test_state_of_a_finish_more_than_a_window_after_the_one_before_is_late() -> None:
    seen = Seen(runs=((_ago(31), _ago(30)), (_ago(3), _ago(2))), beat=None)

    assert state_of(seen, NOW, DAY) is State.LATE


def test_state_of_a_first_finish_more_than_a_window_after_the_first_start_is_late() -> None:
    seen = Seen(runs=((_ago(30), None), (_ago(3), _ago(2))), beat=None)

    assert state_of(seen, NOW, DAY) is State.LATE


def test_state_of_a_finish_at_the_very_end_of_the_window_is_finished() -> None:
    seen = Seen(runs=((_ago(25), _ago(24)),), beat=None)

    assert state_of(seen, NOW, DAY) is State.FINISHED


def test_state_of_a_dead_run_after_a_finish_in_the_window_is_finished() -> None:
    seen = Seen(runs=((_ago(3), _ago(2)), (_ago(1), None)), beat=_ago(seconds=60))

    assert state_of(seen, NOW, DAY) is State.FINISHED


def test_state_of_a_run_that_died_before_the_window_is_dead() -> None:
    seen = Seen(runs=((_ago(90), None),), beat=_ago(89))

    assert state_of(seen, NOW, DAY) is State.DIED


# ---------- watch ----------
class Machine:
    """A clock that moves only when someone waits, and the notifications that were shown."""

    def __init__(self) -> None:
        self.now, self.waits = NOW, 0
        self.shown: list[tuple[str, str]] = []
        self.meanwhile: Callable[[], object] = lambda: None

    def wait(self, seconds: float) -> None:
        self.waits += 1
        self.now += timedelta(seconds=seconds)
        self.meanwhile()

    def notify(self, title: str, text: str) -> str | None:
        self.shown.append((title, text))
        return None

    def watch(self, out: Path) -> tuple[int, list[str]]:
        code, said = watch(out, out / "state", DAY, self.notify, now=lambda: self.now, wait=self.wait)
        return code, said.splitlines()


@pytest.fixture
def machine() -> Machine:
    return Machine()


@pytest.fixture
def out(tmp_path: Path) -> Path:
    """The run folder. Its alert file would be beside it."""
    return tmp_path / "runs" / "pilot"


@pytest.fixture
def run(out: Path) -> Iterator[RunJournal]:
    """A run that started an hour ago and holds the lease."""
    with closing(open_journal(out / "state")) as journal:
        run = journal.for_run("run-1")
        run.take_lease(_ago(1), LASTS)
        yield run


def test_watch_after_a_finish_in_time_says_so_and_raises_nothing(
    out: Path, run: RunJournal, machine: Machine
) -> None:
    run.release(_ago(0.5), finished=True)

    code, said = machine.watch(out)

    assert (code, said[0]) == (0, "ok: a run finished in the window")
    assert (machine.shown, [path.name for path in out.parent.iterdir()]) == ([], ["pilot"])


def test_watch_where_nothing_ever_ran_raises_the_alert(out: Path, machine: Machine) -> None:
    code, said = machine.watch(out)

    assert (code, said[0]) == (3, "ALERT: no run finished in time")
    assert "no run has ever started" in machine.shown[0][1]
    assert "no run has ever started" in (out.parent / "pilot.watchdog.alert.txt").read_text(encoding="utf-8")


def test_watch_of_a_run_whose_machine_just_woke_looks_again_and_raises_nothing(
    out: Path, run: RunJournal, machine: Machine
) -> None:
    machine.meanwhile = lambda: run.beat(machine.now, LASTS)

    code, said = machine.watch(out)

    assert (code, said[0], machine.shown) == (0, "ok: a run is at work", [])


def test_watch_of_a_run_that_was_killed_looks_twice_and_raises_the_alert(
    out: Path, run: RunJournal, machine: Machine
) -> None:
    code, _ = machine.watch(out)

    assert (code, machine.waits) == (3, 1)
    assert "a run died midway" in machine.shown[0][1]


def _change(out: Path, sql: str) -> None:
    with closing(sqlite3.connect(out / "state" / JOURNAL_FILE, isolation_level=None)) as db:
        db.execute(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE runs SET started = 'soon'",
        "UPDATE runs SET started = '2031-03-07T09:00:00'",
        "DROP TABLE lease",
    ],
    ids=["no time", "a time with no zone", "no table"],
)
def test_watch_of_a_journal_that_makes_no_sense_raises_the_alert(
    out: Path, run: RunJournal, machine: Machine, sql: str
) -> None:
    _change(out, sql)

    code, _ = machine.watch(out)

    assert (code, "the journal cannot be read" in machine.shown[0][1]) == (3, True)


def test_watch_of_a_journal_that_is_no_database_raises_the_alert(out: Path, machine: Machine) -> None:
    (out / "state").mkdir(parents=True)
    (out / "state" / JOURNAL_FILE).write_text("a planted secret", encoding="utf-8")

    code, _ = machine.watch(out)

    assert (code, "the journal cannot be read" in machine.shown[0][1]) == (3, True)


def test_watch_after_a_finish_takes_away_the_alert_of_before(
    out: Path, run: RunJournal, machine: Machine
) -> None:
    machine.watch(out)
    run.release(_ago(), finished=True)

    code, said = machine.watch(out)

    assert (code, "the earlier alert is over, so its file is removed" in said) == (0, True)
    assert [path.name for path in out.parent.iterdir()] == ["pilot"]


def test_watch_gives_the_times_and_the_window(out: Path, run: RunJournal, machine: Machine) -> None:
    run.release(_ago(0.5), finished=True)

    _, said = machine.watch(out)

    assert said[1:] == [
        "last start: 2031-03-07 08:00 UTC, last finish: 2031-03-07 08:30 UTC, runs: 1",
        "window: 24 h, checked: 2031-03-07 09:00 UTC",
    ]


def test_watch_with_no_finish_ever_says_never(out: Path, run: RunJournal, machine: Machine) -> None:
    machine.watch(out)

    assert "last finish: never" in machine.shown[0][1]


def test_watch_says_nothing_of_a_request_in_the_alert(out: Path, run: RunJournal, machine: Machine) -> None:
    run.start_task(OUTCOME.outcome.task_id)
    with closing(open_journal(out / "state")) as journal:
        journal.for_drafts().record_outcome(OUTCOME)

    code, said = machine.watch(out)

    kept = (out.parent / "pilot.watchdog.alert.txt").read_text(encoding="utf-8")
    everything = f"{said}{kept}{machine.shown}"
    assert (code, OUTCOME.outcome.task_id in everything) == (3, False)
    assert OUTCOME.outcome.employee_message not in everything


def test_watch_changes_nothing_that_the_run_left(out: Path, run: RunJournal, machine: Machine) -> None:
    left = {path: path.read_bytes() for path in out.rglob("*") if path.is_file()}

    machine.watch(out)

    assert {path: path.read_bytes() for path in out.rglob("*") if path.is_file()} == left


# ---------- a run that was killed while it wrote ----------
def test_watch_of_a_run_killed_in_the_middle_of_a_write_raises_the_alert(
    out: Path, tmp_path: Path, run: RunJournal, machine: Machine
) -> None:
    # The rollback file stays beside the journal, and only the next run may use it.
    state = tmp_path / "killed" / "state"
    with closing(sqlite3.connect(out / "state" / JOURNAL_FILE, isolation_level=None)) as db:
        db.execute("PRAGMA cache_size = 1")
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE much(text TEXT)")
        db.execute("INSERT INTO much VALUES (zeroblob(200000))")
        shutil.copytree(out / "state", state)

    code, said = machine.watch(tmp_path / "killed")

    assert (code, said[1]) == (3, "the journal cannot be read")
