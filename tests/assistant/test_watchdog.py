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
from core.telemetry.tracing import FOLDER, trace_file
from tests.journal.rows import OUTCOME
from tests.report.asked import CLEAN, FAILED, ONE_FALLBACK, leave_asks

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

    assert (code, said[0]) == (3, "ALERT: Work Assistant: no run finished in time")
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

    assert said[1:3] == [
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


# ---------- the model asks ----------
@pytest.fixture
def finished(run: RunJournal) -> None:
    """The missed-run check has nothing to tell."""
    run.release(_ago(0.5), finished=True)


@pytest.mark.usefixtures("finished")
def test_watch_with_too_many_asks_affected_raises_an_alert_of_its_own(out: Path, machine: Machine) -> None:
    leave_asks(out / "state", *[ONE_FALLBACK] * 3, *[CLEAN] * 5, started=_ago(1))

    code, _ = machine.watch(out)

    title = "Work Assistant: too many model asks needed a fallback or failed"
    text = (
        "3 of 8 (37.5%) that started in the window. More than 10% and at least 3 is too many\n"
        "window: 24 h, checked: 2031-03-07 09:00 UTC"
    )
    assert (code, machine.shown) == (3, [(title, text)])
    assert (out.parent / "pilot.fallbacks.alert.txt").read_text("utf-8") == f"ALERT: {title}\n{text}\n"


@pytest.mark.usefixtures("finished")
@pytest.mark.parametrize(
    ("hours", "code"), [(24, 3), (24.01, 0), (-24, 3), (-24.01, 0)], ids=["edge", "before", "ahead", "after"]
)
def test_watch_counts_only_the_asks_that_started_in_the_window(
    out: Path, machine: Machine, hours: float, code: int
) -> None:
    leave_asks(out / "state", *[FAILED] * 3, started=_ago(hours))

    assert machine.watch(out)[0] == code


@pytest.mark.usefixtures("finished")
def test_watch_with_many_clean_asks_before_the_window_still_sees_the_outage_in_it(
    out: Path, machine: Machine
) -> None:
    leave_asks(out / "state", *[CLEAN] * 60, task_id="T-1", started=_ago(30))
    leave_asks(out / "state", *[FAILED] * 3, *[CLEAN] * 5, task_id="T-2", started=_ago(1))

    assert machine.watch(out)[0] == 3


@pytest.mark.usefixtures("finished")
def test_watch_with_a_few_asks_affected_says_how_many(out: Path, machine: Machine) -> None:
    leave_asks(out / "state", ONE_FALLBACK, *[CLEAN] * 7, started=_ago(1))

    code, said = machine.watch(out)

    told = "ok: of the model asks in the window, 1 of 8 (12.5%) needed a fallback or failed"
    assert (code, said[-1], machine.shown) == (0, told, [])


@pytest.mark.usefixtures("finished")
def test_watch_with_no_ask_in_the_window_says_so(out: Path, machine: Machine) -> None:
    leave_asks(out / "state", CLEAN, started=_ago(30))

    code, said = machine.watch(out)

    assert (code, said[-1]) == (0, "ok: no model ask in the window")


# ---------- trace files that cannot be read ----------
def _damage_an_ask(state: Path, old: str, new: str) -> None:
    file = trace_file(state, "T-1")
    first, ask, *rest = file.read_text("utf-8").splitlines(keepends=True)
    file.write_text("".join([first, ask.replace(old, new), *rest]), "utf-8")


@pytest.mark.usefixtures("finished")
@pytest.mark.parametrize(
    ("old", "new"),
    [('"failed": true', '"fail'), ("2031-", "a planted secret"), ("+00:00", "")],
    ids=["half a line", "no time", "no zone"],
)
def test_watch_with_a_line_it_cannot_read_counts_the_rest(
    out: Path, machine: Machine, old: str, new: str
) -> None:
    leave_asks(out / "state", *[FAILED] * 3, task_id="T-1", started=_ago(1))
    leave_asks(out / "state", *[FAILED] * 3, task_id="T-2", started=_ago(1))
    _damage_an_ask(out / "state", old, new)

    code, said = machine.watch(out)

    assert (code, "warning: not counted, because they cannot be read: 1 trace line" in said) == (3, True)


@pytest.mark.usefixtures("finished")
def test_watch_with_a_trace_file_it_cannot_read_counts_the_rest(out: Path, machine: Machine) -> None:
    leave_asks(out / "state", *[FAILED] * 3, started=_ago(1))
    (out / "state" / FOLDER / "T-9.jsonl").mkdir()  # nobody can read a folder as a file

    code, said = machine.watch(out)

    assert (code, "warning: not counted, because they cannot be read: 1 trace file" in said) == (3, True)


@pytest.mark.usefixtures("finished")
def test_watch_with_a_trace_folder_it_cannot_list_says_so(out: Path, machine: Machine) -> None:
    (out / "state" / FOLDER).write_text("a planted secret", encoding="utf-8")

    code, said = machine.watch(out)

    told = "warning: the trace files cannot be read, so no model ask is counted"
    assert (code, said[0], said[-1]) == (0, "ok: a run finished in the window", told)


def test_watch_with_a_trace_folder_it_cannot_list_still_raises_the_alert_of_a_missed_run(
    out: Path, run: RunJournal, machine: Machine
) -> None:
    (out / "state" / FOLDER).write_text("a planted secret", encoding="utf-8")

    code, said = machine.watch(out)

    assert (code, said[0], len(machine.shown)) == (3, "ALERT: Work Assistant: no run finished in time", 1)


# ---------- two alerts, each with its own end ----------
def _alert_files(out: Path) -> list[str]:
    return sorted(path.name for path in out.parent.iterdir() if path.is_file())


def test_watch_with_both_alerts_shows_both_and_keeps_a_file_for_each(
    out: Path, run: RunJournal, machine: Machine
) -> None:
    leave_asks(out / "state", *[FAILED] * 3, started=_ago(1))

    code, _ = machine.watch(out)

    assert (code, len(machine.shown)) == (3, 2)
    assert _alert_files(out) == ["pilot.fallbacks.alert.txt", "pilot.watchdog.alert.txt"]


def test_watch_after_the_missed_run_is_over_keeps_the_alert_on_the_asks(
    out: Path, run: RunJournal, machine: Machine
) -> None:
    leave_asks(out / "state", *[FAILED] * 3, started=_ago(1))
    machine.watch(out)
    run.release(_ago(), finished=True)

    code, _ = machine.watch(out)

    assert (code, _alert_files(out)) == (3, ["pilot.fallbacks.alert.txt"])


def test_watch_after_the_asks_leave_the_window_keeps_the_alert_of_a_missed_run(
    out: Path, run: RunJournal, machine: Machine
) -> None:
    leave_asks(out / "state", *[FAILED] * 3, started=_ago(23))
    machine.watch(out)
    machine.now += timedelta(hours=2)

    code, said = machine.watch(out)

    assert (code, _alert_files(out)) == (3, ["pilot.watchdog.alert.txt"])
    assert "the earlier alert is over, so its file is removed" in said


def _no_file_is_readable(traces: Path) -> None:
    file = traces / "T-1.jsonl"
    file.unlink()
    file.mkdir()


def _no_folder_is_readable(traces: Path) -> None:
    shutil.rmtree(traces)
    traces.write_text("", encoding="utf-8")


@pytest.mark.usefixtures("finished")
@pytest.mark.parametrize("damage", [_no_file_is_readable, _no_folder_is_readable], ids=["file", "folder"])
def test_watch_that_cannot_read_the_traces_does_not_call_an_earlier_alert_over(
    out: Path, machine: Machine, damage: Callable[[Path], None]
) -> None:
    leave_asks(out / "state", *[FAILED] * 3, task_id="T-1", started=_ago(1))
    machine.watch(out)
    damage(out / "state" / FOLDER)

    code, said = machine.watch(out)

    assert (code, _alert_files(out)) == (3, ["pilot.fallbacks.alert.txt"])
    assert said[-1] == "ALERT: the earlier one on the model asks stands until every trace file can be read"


def test_watch_with_too_many_asks_affected_names_no_request(
    out: Path, run: RunJournal, machine: Machine
) -> None:
    leave_asks(out / "state", *[FAILED] * 3, task_id="T-77", started=_ago(1))

    _, said = machine.watch(out)

    kept = [(out.parent / name).read_text("utf-8") for name in _alert_files(out)]
    assert [text for text in ("T-77", "M1", "timeout") if text in f"{said}{kept}{machine.shown}"] == []


# ---------- the text of an exception ----------
SECRET = "Heron42lake"


def _spoil_the_journal(state: Path) -> None:
    _change(state.parent, f"UPDATE runs SET started = '{SECRET}'")


def _spoil_a_line(state: Path) -> None:
    _damage_an_ask(state, "2031-", SECRET)


@pytest.mark.parametrize(
    ("spoil", "told"),
    [
        (_spoil_the_journal, "the journal cannot be read"),
        (_spoil_a_line, "they cannot be read: 1 trace line"),
    ],
    ids=["the journal", "a trace line"],
)
def test_watch_tells_that_something_cannot_be_read_without_the_text_of_the_exception(
    out: Path, run: RunJournal, machine: Machine, spoil: Callable[[Path], None], told: str
) -> None:
    leave_asks(out / "state", *[FAILED] * 4, task_id="T-1", started=_ago(1))
    spoil(out / "state")

    _, said = machine.watch(out)

    kept = [(out.parent / name).read_text("utf-8") for name in _alert_files(out)]
    everything = f"{said}{kept}{machine.shown}"
    assert (told in everything, SECRET in everything) == (True, False)


def test_watch_of_a_trace_folder_it_cannot_list_does_not_show_the_text_of_the_exception(
    out: Path, tmp_path: Path, machine: Machine
) -> None:
    state = tmp_path / SECRET  # the exception names the folder
    state.mkdir()
    (state / FOLDER).write_text("", encoding="utf-8")

    _, said = watch(out, state, DAY, machine.notify, now=lambda: machine.now, wait=machine.wait)

    assert ("the trace files cannot be read" in said, SECRET in f"{said}{machine.shown}") == (True, False)
