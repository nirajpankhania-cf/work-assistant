"""Holds the run's lease for as long as the run works (ARCHITECTURE.md §8.3).

The heartbeat comes from a thread of its own with its own connection, so a request that waits minutes for a
model does not lose the lease. A second run watches the heartbeat: one that moves belongs to a live run, and
one that stays still until the lease runs out to a dead run. Nothing asks the system if a process is alive.
"""

import threading
import time
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager, suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path

from core.journal import RunJournal, open_journal

BEAT = timedelta(seconds=2)
LASTS = timedelta(seconds=10)
_LOOK = 0.5  # seconds between two looks at another run's heartbeat


class Busy(Exception):
    """Another run is at work on this state folder."""


def _now() -> datetime:
    return datetime.now(UTC)


def is_alive(beat: datetime, now: datetime) -> bool:
    """For a reader of the journal: `take_lease` gives the lease away when this is false."""
    return abs(now - beat) < LASTS


@contextmanager
def held(
    state_folder: Path,
    run_id: str,
    *,
    now: Callable[[], datetime] = _now,
    wait: Callable[[float], None] = time.sleep,
) -> Iterator[RunJournal]:
    """Raises Busy. Waits only when a run was killed here moments ago."""
    with closing(open_journal(state_folder)) as journal:
        run = journal.for_run(run_id)
        first = beat = run.take_lease(now(), LASTS)
        while beat is not None:
            if beat != first:
                raise Busy
            wait(_LOOK)
            beat = run.take_lease(now(), LASTS)
        ended = threading.Event()
        beating = threading.Thread(target=_keep_beating, args=(state_folder, run_id, now, ended), daemon=True)
        beating.start()
        try:
            yield run
        finally:
            ended.set()
            beating.join()
            with suppress(Exception):  # the work is done. A lease nobody let go runs out by itself.
                run.release(now())


def _keep_beating(
    state_folder: Path, run_id: str, now: Callable[[], datetime], ended: threading.Event
) -> None:
    with closing(open_journal(state_folder)) as journal:
        run = journal.for_run(run_id)
        while not ended.wait(BEAT.total_seconds()):
            try:
                if not run.beat(now(), LASTS):
                    return  # another run has it. The runner asks before each request, and stops.
            except Exception:  # a journal that is locked or a disk that is full. The next beat may pass.
                continue
