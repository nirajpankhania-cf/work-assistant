"""The airlock: what of a body may leave the gateway (ARCHITECTURE.md §5.4).

Pure functions over one response body. No HTTP, clock, model or file.
"""

import re
from collections.abc import Callable, Iterator, Mapping
from typing import Any, NoReturn

Row = dict[str, Any]
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_TIME = re.compile(r"[0-9]{2}:[0-9]{2}(:[0-9]{2})?")
_MOMENT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:.]{5,15}(Z|[+-][0-9]{2}:[0-9]{2})?")
_ADDRESS = re.compile(r"[^\s@\"<>(),;:]{1,64}@[^\s@\"<>(),;:]{1,255}")
_FLAG = re.compile(r"[a-z][a-z_]{0,19}")


class Register:
    """The strings the airlock cut from one task's sources, in memory only (§5.4).

    It shows a count, never a value, and it cannot be copied or saved.
    """

    __slots__ = ("_cut",)

    def __init__(self) -> None:
        self._cut: set[str] = set()

    def add(self, text: str) -> None:
        if text.strip():  # a blank is in every output
            self._cut.add(text)

    def found_in(self, outbound: str) -> bool:
        return any(text in outbound for text in self._cut)

    def __repr__(self) -> str:
        return f"<Register: {len(self._cut)} withheld>"

    def __reduce__(self) -> NoReturn:
        raise TypeError("the restricted register is never saved")


def admit(route: str, body: Row, register: Register, own_address: str | None) -> Row:
    """The body an agent may see. What is cut from it goes to the register."""
    if route not in _ROWS:
        return body
    key, keep = _ROWS[route]
    admitted: Row = {name: body[name] for name in _WINDOW if _fits(_ID, body.get(name))}
    rows = body.get(key)
    if isinstance(rows, list):
        kept = [(row, keep(row, own_address) if isinstance(row, dict) else None) for row in rows]
        admitted[key] = [after for _, after in kept if after is not None]
        for before, after in kept:
            _register_cut(before, after, register, own_address)
    elif key in body:
        admitted[key] = []
        _register_cut(rows, None, register, own_address)
    return admitted


def _register_cut(before: object, after: object, register: Register, own_address: str | None) -> None:
    kept = {*_strings(after), own_address}
    for text in _strings(before):
        if text not in kept:
            register.add(text)


def _strings(value: object) -> Iterator[str]:
    """Every string that could be private. A loop, not a recursion: the service decides how deep a body is."""
    pending = [value]
    while pending:
        value = pending.pop()
        if isinstance(value, str):
            yield value
        elif isinstance(value, dict):
            pending.extend(v for k, v in value.items() if not (k in _NOT_PRIVATE and _fits(_ID, v)))
        elif isinstance(value, list):
            pending.extend(value)


def _event(row: Row, own_address: str | None) -> Row | None:
    """The row, or what a private event keeps. None withholds it."""
    if row.get("private") is False:
        return row
    kept = _only(row, _PRIVATE_EVENT)
    if kept is None:
        return None
    return {**kept, "private": True, "title": None, "location": None, "organizer": None, "attendees": []}


def _message(row: Row, own_address: str | None) -> Row | None:
    """The row if the employee sent it. Text that is None marks a third party's, here and nowhere else."""
    if _is_own(row.get("from"), own_address) and isinstance(row.get("text"), str):
        return row
    kept = _only(row, _THIRD_PARTY_MESSAGE)
    return None if kept is None else {**kept, "text": None}


def _is_own(sender: object, own_address: str | None) -> bool:
    """ASCII only: lower() turns the Kelvin sign into a k, so a look-alike address could pass as equal."""
    if not own_address or not isinstance(sender, str):
        return False
    return sender.isascii() and own_address.isascii() and sender.lower() == own_address.lower()


def _only(row: Row, shapes: Mapping[str, re.Pattern[str]]) -> Row | None:
    """The named fields. None if one holds anything but its own shape, because that could be private text."""
    if not all(_fits(shape, row.get(name)) for name, shape in shapes.items()):
        return None
    return {name: row[name] for name in shapes}


def _fits(shape: re.Pattern[str], value: object) -> bool:
    return isinstance(value, str) and shape.fullmatch(value) is not None


_NOT_PRIVATE = {"employee_id", "channel"}  # in many outputs, so a registered one would block them
_WINDOW = ("employee_id", "from", "to")
_PRIVATE_EVENT = {
    "event_id": _ID,
    "day": _DAY,
    "start": _TIME,
    "end": _TIME,
    "response": _FLAG,
    "status": _FLAG,
}
_THIRD_PARTY_MESSAGE = {"msg_id": _ID, "sent_at": _MOMENT, "from": _ADDRESS}
_ROWS: Mapping[str, tuple[str, Callable[[Row, str | None], Row | None]]] = {
    "/v1/employees/{id}/calendar": ("events", _event),
    "/v1/employees/{id}/messages": ("messages", _message),
}

UNSCANNED: frozenset[str] = frozenset()


def cut_text(text: str, register: Register) -> str:
    return text
