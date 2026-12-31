"""`assistant watchdog`: did a run finish in time, and did too many model asks need a fallback
(ARCHITECTURE.md §8.3, D-91)? It only reads the journal and the traces, and it never starts a run."""

import time
from collections import Counter
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import NamedTuple

from assistant.alert import ALERT, Alert, Notify, all_clear, raise_alert, stands
from assistant.lease import BEAT, is_alive
from core.journal import JOURNAL_FILE, only_reading
from core.report.kept import count
from core.report.ops import LEAST_AFFECTED, MOST_SHARE, TOO_MANY, Asks, Line, asks_in, traces_in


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
PROGRAM = "Work Assistant"  # a Mac shows an alert as from "Script Editor", so its title must name us
NAME, ASKS = "watchdog", "fallbacks"  # of the two alerts, and so of their files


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
    """The exit code, and the lines to show. The missed run comes first, so that no trace file can stop it."""
    missed, of_runs = _watch_runs(out, state_folder, window, notify, now, wait)
    affected, of_asks = _watch_asks(out, state_folder, window, notify, now())
    return max(missed, affected), "\n".join([*of_runs, *of_asks])


def _watch_runs(
    out: Path,
    state_folder: Path,
    window: timedelta,
    notify: Notify,
    now: Callable[[], datetime],
    wait: Callable[[float], None],
) -> tuple[int, list[str]]:
    state, facts = _look(state_folder, window, now)
    if state not in NORMAL:
        # A machine that just woke shows an old heartbeat until the next one. The two reads of one look can
        # also fall on either side of the moment that a run starts or ends.
        wait(2 * BEAT.total_seconds())
        state, facts = _look(state_folder, window, now)
    facts = f"{facts}{_checked(window, now())}"
    if state in NORMAL:
        return 0, [f"ok: {state}", facts, *all_clear(NAME, out)]
    alert = Alert(NAME, f"{PROGRAM}: no run finished in time", f"{state}\n{facts}")
    return _raised(alert, out, state_folder, notify)


def _raised(alert: Alert, out: Path, state_folder: Path, notify: Notify) -> tuple[int, list[str]]:
    ways = raise_alert(alert, out, state_folder, notify)
    return ALERT, [f"ALERT: {alert.title}", alert.text, *ways]


def _checked(window: timedelta, now: datetime) -> str:
    return f"window: {window / timedelta(hours=1):g} h, checked: {_shown(now)}"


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


# ---------- the model asks ----------
def _watch_asks(
    out: Path, state_folder: Path, window: timedelta, notify: Notify, now: datetime
) -> tuple[int, list[str]]:
    try:
        asks, unread = _count_asks(state_folder, window, now)
    except FileNotFoundError:
        return 0, ["there are no trace files, so no model ask is counted", *all_clear(ASKS, out)]
    except Exception:  # its text may hold anything
        return _unsure(["warning: the trace files cannot be read, so no model ask is counted"], out)
    each = ", ".join(count(number, what) for what, number in unread.items())
    left_out = [f"warning: not counted, because they cannot be read: {each}"] if unread else []
    if asks.too_many:
        facts = (
            f"{asks.counted()} that started in the window. More than {MOST_SHARE:.0%} and at least "
            f"{LEAST_AFFECTED} is too many\n{_checked(window, now)}"
        )
        code, said = _raised(Alert(ASKS, f"{PROGRAM}: {TOO_MANY}", facts), out, state_folder, notify)
        return code, [*said, *left_out]
    told = "ok: no model ask in the window"
    if asks.total:
        told = f"ok: of the model asks in the window, {asks.counted()} needed a fallback or failed"
    if unread["trace file"]:
        return _unsure([told, *left_out], out)
    return 0, [told, *left_out, *all_clear(ASKS, out)]


def _unsure(said: list[str], out: Path) -> tuple[int, list[str]]:
    """What was not read may be the outage that raised the alert, so its file stays and so does the exit code.
    A line that cannot be read does not count here: a run that was killed leaves one for good."""
    if not stands(ASKS, out):
        return 0, said
    return ALERT, [
        *said,
        "ALERT: the earlier one on the model asks stands until every trace file can be read",
    ]


def _count_asks(state_folder: Path, window: timedelta, now: datetime) -> tuple[Asks, Counter[str]]:
    """The asks that started in the window, and what could not be read. The runs of a schedule share a folder.
    Over all of it an old outage would alert for ever, and a new one would be lost among the good runs."""
    unread = Counter[str]()

    def files() -> Iterator[tuple[Line, ...]]:
        for trace in traces_in(state_folder):
            unread["trace file"] += not trace.found
            unread["trace line"] += trace.unread
            yield trace.lines

    def in_window(ask: Line) -> bool:
        try:
            return abs(now - datetime.fromisoformat(ask.started)) <= window
        except (ValueError, TypeError):  # no time, or one with no zone
            unread["trace line"] += 1
            return False

    asks = asks_in(files(), in_window)
    return asks, +unread
