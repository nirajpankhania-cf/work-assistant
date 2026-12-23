"""The egress scan: what may not leave the assistant (ARCHITECTURE.md §5.4, C1 in §5.7).

A pure function over a value about to leave and the task's restricted register. It says where a hit is and
never what it is, so its result may be logged.
"""

from collections.abc import Iterator

from core.gateway.airlock import Register
from core.gateway.secret_scan import secret_spans


def scan(value: object, register: Register) -> tuple[str, ...]:
    """The place of each text that may not leave, such as `entries.0.code`. Empty: the value may leave."""
    return tuple(
        place or "text" for place, text in _texts(value) if register.found_in(text) or secret_spans(text)
    )


def _texts(value: object, place: str = "") -> Iterator[tuple[str, str]]:
    if isinstance(value, str):
        yield place, value
    elif isinstance(value, dict):
        for name, item in value.items():
            yield from _texts(item, f"{place}.{name}" if place else name)
    elif isinstance(value, list | tuple):
        for index, item in enumerate(value):
            yield from _texts(item, f"{place}.{index}" if place else str(index))
