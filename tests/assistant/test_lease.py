"""The lease of a run (§8.3): two runs never work at once, and a dead run holds up the next for seconds."""

import sqlite3
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from assistant.lease import BEAT, LASTS, Busy, held, is_alive
from core.journal import open_journal
from tests.contracts.support import ROOT

START = datetime(2031, 3, 7, 9, 0, tzinfo=UTC)


class Clock:
    """Time that passes only when someone waits."""

    def __init__(self) -> None:
        self.now, self.waited = START, 0.0
        self.each_wait: Callable[[], object] = lambda: None

    def __call__(self) -> datetime:
        return self.now

    def wait(self, seconds: float) -> None:
        self.waited += seconds
        assert self.waited < 60, "it would wait for ever"
        self.now += timedelta(seconds=seconds)
        self.each_wait()


def _left_by_a_dead_run(folder: Path) -> None:
    with closing(open_journal(folder)) as journal:
        journal.for_run("dead").take_lease(START, LASTS)


@pytest.mark.parametrize(
    ("seconds", "alive"), [(0, True), (9.9, True), (-9.9, True), (10, False), (-10, False)], ids=str
)
def test_is_alive_follows_the_rule_that_gives_the_lease_away(seconds: float, alive: bool) -> None:
    assert is_alive(START, START + timedelta(seconds=seconds)) is alive


def test_held_on_a_free_lease_does_not_wait(tmp_path: Path) -> None:
    clock = Clock()

    with held(tmp_path, "run-1", now=clock, wait=clock.wait) as journal:
        assert (journal.holds_lease(), clock.waited) == (True, 0.0)


def test_held_lets_the_lease_go_at_its_end(tmp_path: Path) -> None:
    clock = Clock()
    with held(tmp_path, "run-1", now=clock, wait=clock.wait):
        pass

    with held(tmp_path, "run-2", now=clock, wait=clock.wait):
        assert clock.waited == 0.0


def test_held_takes_over_from_a_dead_run_once_its_heartbeat_has_run_out(tmp_path: Path) -> None:
    _left_by_a_dead_run(tmp_path)
    clock = Clock()

    with held(tmp_path, "run-2", now=clock, wait=clock.wait) as journal:
        assert journal.holds_lease()

    assert LASTS.total_seconds() <= clock.waited <= LASTS.total_seconds() + 1


def test_held_beside_a_live_run_is_refused_at_its_next_heartbeat(tmp_path: Path) -> None:
    with closing(open_journal(tmp_path)) as journal:
        live = journal.for_run("live")
        live.take_lease(START, LASTS)
        clock = Clock()
        clock.each_wait = lambda: live.beat(clock.now, LASTS)

        with pytest.raises(Busy), held(tmp_path, "run-2", now=clock, wait=clock.wait):
            pass

        assert live.holds_lease()
    assert clock.waited <= BEAT.total_seconds()


@pytest.mark.slow  # it waits as long as SQLite waits for a lock
def test_held_when_the_journal_is_locked_at_the_end_does_not_fail_the_finished_run(tmp_path: Path) -> None:
    clock = Clock()
    finished = False

    with closing(sqlite3.connect(tmp_path / "journal.sqlite", isolation_level=None)) as other:
        with held(tmp_path, "run-1", now=clock, wait=clock.wait):
            other.execute("BEGIN IMMEDIATE")
        finished = True

    assert finished


# ---------- real processes ----------
CHILD = Path(__file__).with_name("lease_child.py")


def _command(folder: Path, mode: str) -> list[str]:
    return [sys.executable, str(CHILD), str(folder), mode]


def _try(folder: Path) -> str:
    child = subprocess.run(_command(folder, "try"), capture_output=True, text=True, cwd=ROOT)
    return (child.stdout + child.stderr).strip()


@pytest.fixture
def holder(tmp_path: Path) -> Iterator[subprocess.Popen[str]]:
    """A process that has the lease and is hard at work: its main thread never gives way."""
    child = subprocess.Popen(_command(tmp_path, "work"), stdout=subprocess.PIPE, text=True, cwd=ROOT)
    assert child.stdout is not None and child.stdout.readline().strip() == "held"
    yield child
    child.kill()
    child.communicate()


@pytest.mark.slow
def test_real_second_run_beside_a_busy_one_is_refused(holder: subprocess.Popen[str], tmp_path: Path) -> None:
    time.sleep(LASTS.total_seconds() + 1)  # longer than the lease lasts: only heartbeats can have kept it

    assert _try(tmp_path) == "busy"


@pytest.mark.slow
def test_real_run_after_a_killed_one_takes_over_when_the_lease_has_run_out(
    holder: subprocess.Popen[str], tmp_path: Path
) -> None:
    holder.kill()
    holder.wait()
    began = time.monotonic()

    said = _try(tmp_path)

    assert (said, time.monotonic() - began < LASTS.total_seconds() + 5) == ("held", True)
