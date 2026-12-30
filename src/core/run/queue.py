"""The queue as one run works it (ARCHITECTURE.md §8.3). Pure: the service's reply in, the rows out."""

from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from typing import Any

from core.gateway.airlock import WITHHELD

Received = Mapping[str, Any]


def usable(reply: Received) -> tuple[tuple[Received, ...], int]:
    """The rows that can be reported on, in queue order, and how many could not be."""
    rows = reply.get("tasks")
    listed = rows if isinstance(rows, list) else []
    found: dict[str, Received] = {}
    for row in listed:
        task_id = row.get("task_id") if isinstance(row, dict) else None
        if isinstance(task_id, str) and task_id:
            found.setdefault(task_id, row)
    return tuple(found.values()), len(listed) - len(found)


def has_a_cut(task: Received) -> bool:
    """A secret was cut from the request's own text. The queue is read before any task has a register, so only
    the marker shows it."""
    return WITHHELD in str(task.get("utterance", ""))


def by_time(tasks: Iterable[Received]) -> list[Received]:
    """Oldest first, so that one employee's requests run in the order they made them (§5.5)."""
    return sorted(tasks, key=_received)


def _received(task: Received) -> datetime:
    try:
        received = datetime.fromisoformat(str(task.get("received_at")))
    except ValueError:
        return datetime.max.replace(tzinfo=UTC)
    return received if received.tzinfo else received.replace(tzinfo=UTC)
