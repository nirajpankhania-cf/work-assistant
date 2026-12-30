"""Which resource a request means (AQ-IT-ACCESS-2026, clause 1). Pure: the search itself is the caller's."""

import re
from collections.abc import Iterable

from core.contracts import Id
from core.names import Known
from core.records import Resource

SHORTEST_TERM = 3  # GET /v1/resources refuses a shorter one


def named(mention: str, found: Iterable[Resource]) -> Id | None:
    """The one resource whose whole name the words hold, or None. Never a guess between several.

    Part of a name is not enough here: "a shared drive, but not the Quillon one" holds part of the name
    "Quillon Shared Drive". The whole request is then read (M6).
    """
    words = mention.casefold()
    names = {(name, each.resource_id) for each in found for name in _names(each)}
    held = {(name, resource_id) for name, resource_id in names if _holds(words, name)}
    longest = max((len(name) for name, _ in held), default=0)
    carrying = {resource_id for name, resource_id in held if len(name) == longest}
    return carrying.pop() if len(carrying) == 1 else None


def _names(resource: Resource) -> set[str]:
    return {text.casefold() for text in (resource.name, *resource.aliases)}


def _holds(words: str, name: str) -> bool:
    """The name stands in the words whole, and not as part of a longer word."""
    return re.search(rf"(?<!\w){re.escape(name)}(?!\w)", words) is not None


def search_terms(mention: str) -> tuple[str, ...]:
    """What to ask the directory. It matches a whole term, so one extra word would hide every name."""
    terms = dict.fromkeys((mention, *_parts(mention)))
    return tuple(term for term in terms if len(term) >= SHORTEST_TERM)


def unseen(mention: str) -> Known:
    """A resource that may exist and that no search can show: it holds each word too short to ask for.

    Every other rival is found, because each longer word is searched for on its own.
    """
    short = (word for word in mention.split() if all(len(part) < SHORTEST_TERM for part in _parts(word)))
    return Known(record_id="", names=(" ".join(short),))


def _parts(text: str) -> list[str]:
    return re.findall(r"\w+", text)
