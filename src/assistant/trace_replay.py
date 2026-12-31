"""`assistant trace replay`: a finished run, for a Phoenix on this machine (ARCHITECTURE.md §7.2, D-90)."""

from datetime import datetime
from pathlib import Path

from assistant.lease import is_alive
from core.journal import JournalUnread, only_reading
from core.report.kept import count
from core.run.worker import RunStopped
from core.telemetry.phoenix import NotThisMachine, Sender, sending
from core.telemetry.replay import Found, spans_of


def replay(state_folder: Path, phoenix: str, now: datetime) -> str:
    """Sends the traces and returns the lines to show. Raises RunStopped."""
    try:
        with sending(phoenix) as send:
            return _send_all(state_folder, phoenix, send, now)
    except NotThisMachine:
        raise RunStopped("Phoenix must be on this machine, for example http://127.0.0.1:6006") from None


def _send_all(state_folder: Path, phoenix: str, send: Sender, now: datetime) -> str:
    try:
        with only_reading(state_folder) as journal:
            tasks, runs, beat = journal.started_tasks(), journal.runs(), journal.last_beat()
    except JournalUnread:
        raise RunStopped("there is no journal of a run to read there") from None
    session = runs[0][0].isoformat() if runs else ""  # the run, by when it first started
    at_work = beat is not None and is_alive(beat, now)  # an old heartbeat belongs to a run that was killed
    sent: list[int] = []  # the spans of each request
    every: list[Found] = []
    for task_id in tasks:
        try:
            found = spans_of(state_folder, task_id, session, at_work=at_work)
        except OSError:
            continue
        every.append(found)
        if not found.spans:
            continue
        if not send(found.spans):
            raise RunStopped(_cut_off(phoenix, sent, len(tasks)))
        sent.append(len(found.spans))
    said = f"sent {count(sum(sent), 'span')} of {count(len(sent), 'request')} to {phoenix}"
    return "\n".join([said, *_left_out(every, len(tasks))])


def _cut_off(phoenix: str, sent: list[int], tasks: int) -> str:
    if not sent:
        return (
            f"no Phoenix at {phoenix} said that it took the first request. scripts/phoenix.sh starts one. "
            "The same command again adds nothing twice"
        )
    return (
        f"Phoenix at {phoenix} stopped taking traces. Only {count(sum(sent), 'span')} of {len(sent)} of "
        f"{count(tasks, 'request')} were sent. The same command again adds only what is missing"
    )


def _left_out(every: list[Found], tasks: int) -> list[str]:
    skipped, running = sum(found.skipped for found in every), sum(found.running for found in every)
    ownerless = sum(found.no_request for found in every)
    # Its file cannot be read, or is empty, or has no line that can be read.
    untraced = tasks - sum(bool(found.spans or found.running or found.no_request) for found in every)
    return [
        text
        for number, text in (
            (skipped, f"skipped: {count(skipped, 'line')}, damaged or there twice"),
            (running, f"not sent: {count(running, 'request')} with no end yet, because the run is at work"),
            (ownerless, f"not sent: {count(ownerless, 'start')} of a request whose own lines are lost"),
            (untraced, f"not sent: {count(untraced, 'request')} with no trace that can be read"),
        )
        if number
    ]
