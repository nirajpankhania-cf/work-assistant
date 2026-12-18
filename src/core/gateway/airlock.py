"""The airlock: what of a body may leave the gateway (ARCHITECTURE.md §5.4).

Pure functions over one response body. No HTTP, clock, model or file.
"""

import re
from collections.abc import Callable, Mapping
from typing import Any

Row = dict[str, Any]
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_TIME = re.compile(r"[0-9]{2}:[0-9]{2}(:[0-9]{2})?")
_FLAG = re.compile(r"[a-z][a-z_]{0,19}")


class Register:
    pass


def admit(route: str, body: Row, register: Register, own_address: str | None) -> Row:
    """The body an agent may see."""
    if route not in _ROWS:
        return body
    key, keep = _ROWS[route]
    admitted = {name: body[name] for name in _WINDOW if _fits(_ID, body.get(name))}
    if key in body:
        rows = body[key] if isinstance(body[key], list) else []
        kept = (keep(row) for row in rows if isinstance(row, dict))
        admitted[key] = [row for row in kept if row is not None]
    return admitted


def _event(row: Row) -> Row | None:
    """The row, or what a private event keeps. None withholds it."""
    if row.get("private") is False:
        return row
    kept = _only(row, _PRIVATE_EVENT)
    if kept is None:
        return None
    return {**kept, "private": True, "title": None, "location": None, "organizer": None, "attendees": []}


def _only(row: Row, shapes: Mapping[str, re.Pattern[str]]) -> Row | None:
    """The named fields. None if one holds anything but its own shape, because that could be private text."""
    if not all(_fits(shape, row.get(name)) for name, shape in shapes.items()):
        return None
    return {name: row[name] for name in shapes}


def _fits(shape: re.Pattern[str], value: object) -> bool:
    return isinstance(value, str) and shape.fullmatch(value) is not None


_WINDOW = ("employee_id", "from", "to")
_PRIVATE_EVENT = {
    "event_id": _ID,
    "day": _DAY,
    "start": _TIME,
    "end": _TIME,
    "response": _FLAG,
    "status": _FLAG,
}
_ROWS: Mapping[str, tuple[str, Callable[[Row], Row | None]]] = {
    "/v1/employees/{id}/calendar": ("events", _event)
}
