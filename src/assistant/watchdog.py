"""`assistant watchdog`: did a run finish in time (ARCHITECTURE.md §8.3, D-91)? It only reads the journal, and
it never starts a run."""

import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import NamedTuple

from assistant.alert import ALERT, Alert, Notify, all_clear, raise_alert
from assistant.lease import BEAT, is_alive
from core.journal import JOURNAL_FILE, only_reading


class State(StrEnum):
    FINISHED = "a run finished in the window"
    LATE = "a run finished in the window, but more than a window after the finish before it"
    RUNNING = "a run is at work"
    TOO_LONG = "a run has been at work for longer than the window"
    DIED = "a run died midway"
    STOPPED = "a run stopped before the end of the queue"
    NOT_STARTED = "no run started in the window"
    NEVER = "no run has ever started"
    UNREAD = "the journal cannot be read"


NORMAL = {State.FINISHED, State.LATE, State.RUNNING}
NAME = "watchdog"


class Seen(NamedTuple):
    """What the journal says, read once."""

    runs: tuple[tuple[datetime, datetime | None], ...]  # start and finish, oldest first
    beat: datetime | None  # of the run that holds the lease


def state_of(seen: Seen, now: datetime, window: timedelta) -> State:
    if not seen.runs:
        return State.NEVER
    finishes = sorted(finish for _, finish in seen.runs if finish)
    if any(abs(now - finish) <= window for finish in finishes):
        before = finishes[-2] if len(finishes) > 1 else seen.runs[0][0]
        return State.LATE if finishes[-1] - before > window else State.FINISHED
    started_in_time = abs(now - seen.runs[-1][0]) <= window
    if seen.beat is not None:
        if not is_alive(seen.beat, now):
            return State.DIED
        return State.RUNNING if started_in_time else State.TOO_LONG
    return State.STOPPED if started_in_time else State.NOT_STARTED


def _now() -> datetime:
    return datetime.now(UTC)


def watch(
    out: Path,
    state_folder: Path,
    window: timedelta,
    notify: Notify,
    *,
    now: Callable[[], datetime] = _now,
    wait: Callable[[float], None] = time.sleep,
) -> tuple[int, str]:
    """The exit code, and the lines to show."""
    state, facts = _look(state_folder, window, now)
    if state not in NORMAL:
        # A machine that just woke shows an old heartbeat until the next one. The two reads of one look can
        # also fall on either side of the moment that a run starts or ends.
        wait(2 * BEAT.total_seconds())
        state, facts = _look(state_folder, window, now)
    facts = f"{facts}window: {window / timedelta(hours=1):g} h, checked: {_shown(now())}"
    if state in NORMAL:
        return 0, "\n".join([f"ok: {state}", facts, *all_clear(NAME, out)])
    alert = Alert(NAME, "no run finished in time", f"{state}\n{facts}")
    ways = raise_alert(alert, out, state_folder, notify)
    return ALERT, "\n".join([f"ALERT: {alert.title}", alert.text, *ways])


def _look(state_folder: Path, window: timedelta, now: Callable[[], datetime]) -> tuple[State, str]:
    try:
        (state_folder / JOURNAL_FILE).stat()
        with only_reading(state_folder) as journal:
            seen = Seen(journal.runs(), journal.last_beat())
        return state_of(seen, now(), window), _facts(seen)
    except (FileNotFoundError, NotADirectoryError):
        return State.NEVER, ""
    except Exception:  # whatever is wrong with it, the operator must hear of it
        return State.UNREAD, ""


def _facts(seen: Seen) -> str:
    if not seen.runs:
        return ""
    finishes = [finish for _, finish in seen.runs if finish]
    last_finish = _shown(max(finishes)) if finishes else "never"
    return f"last start: {_shown(seen.runs[-1][0])}, last finish: {last_finish}, runs: {len(seen.runs)}\n"


def _shown(moment: datetime) -> str:
    return f"{moment.astimezone(UTC):%Y-%m-%d %H:%M} UTC"
