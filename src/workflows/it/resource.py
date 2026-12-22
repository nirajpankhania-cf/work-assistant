"""Which resource a request means (AQ-IT-ACCESS-2026, clause 1). Pure: the search itself is the caller's."""

from collections.abc import Iterable

from core.contracts import Id
from core.records import Resource


def named(mention: str, found: Iterable[Resource]) -> Id | None:
    """The one resource the words name, or None. Never a guess between several."""
    raise NotImplementedError
