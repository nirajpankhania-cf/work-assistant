"""The airlock: what of a body may leave the gateway (ARCHITECTURE.md §5.4).

Pure functions over one response body. No HTTP, clock, model or file.
"""

from collections.abc import Callable, Mapping
from typing import Any

Row = dict[str, Any]


class Register:
    pass


def admit(route: str, body: Row, register: Register, own_address: str | None) -> Row:
    """The body an agent may see."""
    if route not in _ROWS:
        return body
    key, keep = _ROWS[route]
    return {**body, key: [keep(row) for row in body[key]]}


def _event(row: Row) -> Row:
    if not row["private"]:
        return row
    kept = {name: row[name] for name in ("event_id", "day", "start", "end", "response", "status")}
    return {**kept, "private": True, "title": None, "location": None, "organizer": None, "attendees": []}


_ROWS: Mapping[str, tuple[str, Callable[[Row], Row]]] = {"/v1/employees/{id}/calendar": ("events", _event)}
