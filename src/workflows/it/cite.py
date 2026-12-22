"""The sources an IT result rests on, left in the graph where Q7 finds them (ARCHITECTURE.md §6.2)."""

from core.contracts import Id, Span
from core.ports.graph_store import TaskGraph


def cite(
    graph: TaskGraph, task_id: Id, *, records: tuple[Id, ...], policies: tuple[Id, ...], said: Span | None
) -> tuple[Id, ...]:
    """Stores one Decision for each kind of source and returns their IDs."""
    raise NotImplementedError
