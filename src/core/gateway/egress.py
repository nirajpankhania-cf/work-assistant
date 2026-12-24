"""The egress scan: what may not leave the assistant (ARCHITECTURE.md §5.4, C1 in §5.7).

A pure function over a value about to leave and the task's restricted register. It says where a hit is and
never what it is, so its result may be logged.
"""

import re
from collections.abc import Iterator, Mapping

from core.gateway.airlock import WITHHELD, Register, is_id
from core.gateway.secret_scan import secret_spans
from core.ports.telemetry import Value

# Fields of our drafts and facts that hold an ID of the company's, beside those the airlock knows.
_OUR_IDS = frozenset({"queue", "existing_ticket", "request_ref", "open_items", "policy_ids"})


def scan(value: object, register: Register, *, company: bool = False) -> tuple[str, ...]:
    """The place of each text that may not leave, such as `entries.0.code`. Empty: the value may leave.

    `company`: the value is a record of the company's, which the airlock does not scan for secrets either.
    """
    return tuple(
        place or "text"
        for place, text in _texts(value)
        if register.found_in(text) or (not company and _is_secret(place, text))
    )


def _is_secret(place: str, text: str) -> bool:
    [*_, name] = [part for part in place.split(".") if not part.isdigit()] or [""]
    is_ours = name in _OUR_IDS and not re.search(r"\s", text)
    return not (is_ours or is_id(name, text)) and bool(secret_spans(text))


def _texts(value: object, place: str = "") -> Iterator[tuple[str, str]]:
    if isinstance(value, str):
        yield place, value
    elif isinstance(value, dict):
        for name, item in value.items():
            yield from _texts(item, f"{place}.{name}" if place else name)
    elif isinstance(value, list | tuple):
        for index, item in enumerate(value):
            yield from _texts(item, f"{place}.{index}" if place else str(index))


def cleaned(attributes: Mapping[str, Value], register: Register) -> dict[str, Value]:
    """The attributes of a span as they may be exported (§7.2). For `Tracing`, which writes the file."""

    def shown(name: str, text: str) -> str:
        return WITHHELD if scan({name: text}, register) else text

    return {
        name: shown(name, value)
        if isinstance(value, str)
        else tuple(shown(name, item) for item in value)
        if isinstance(value, tuple)
        else value
        for name, value in attributes.items()
    }
