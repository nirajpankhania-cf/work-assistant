"""Which resource a request means (AQ-IT-ACCESS-2026, clause 1). Pure: the search itself is the caller's."""

from collections.abc import Iterable

from core.contracts import Id
from core.records import Resource


def named(mention: str, found: Iterable[Resource]) -> Id | None:
    """The one resource the words name, or None. Never a guess between several."""
    words = mention.casefold()
    carrying = {each.resource_id for each in found if words in _names(each)}
    return carrying.pop() if len(carrying) == 1 else None


def _names(resource: Resource) -> set[str]:
    return {text.casefold() for text in (resource.name, *resource.aliases)}
