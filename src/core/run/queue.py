"""The queue as one run works it (ARCHITECTURE.md §8.3). Pure: the service's reply in, the rows out."""

from collections.abc import Mapping
from typing import Any

Received = Mapping[str, Any]


def usable(reply: Received) -> tuple[tuple[Received, ...], int]:
    """The rows that can be reported on, in queue order, and how many could not be."""
    return (), 0
