"""Which served policies govern a request (ARCHITECTURE.md §2.4). The specialists cite these, by ID.

Read from the title and the lines under it, because an ID is the company's and may differ on another service.
"""

import re
from collections.abc import Mapping
from datetime import date
from itertools import takewhile

from core.contracts import Id, Workflow
from core.graph.build import policy_headers

# A policy for every request says so, or is about how the assistant acts for the employee.
_EVERY = r"\b(?:every request|all requests|delegated|confirmation|consent)\b"
_GOVERNS: Mapping[Workflow, re.Pattern[str]] = {
    "timesheet": re.compile(rf"\btimesheets?\b|{_EVERY}"),
    "travel": re.compile(rf"\b(?:travel|trips?)\b|{_EVERY}"),
    "it": re.compile(rf"\baccess\b|{_EVERY}"),
}


def _top(text: str) -> str:
    """The title and the lines under it, up to the first blank line, however the lines end."""
    title, *under = text.splitlines() or [""]
    return "\n".join([title, *takewhile(str.strip, under)])


def governing(served: Mapping[str, str], on: date) -> Mapping[Workflow, tuple[Id, ...]]:
    """The policies in force on that day, for each workflow. `served` holds each policy's text by its ID."""
    in_force = [i for i, header in policy_headers(served, on).items() if header.status == "in_force"]
    headers = {i: _top(served[i]).lower() for i in in_force}
    return {
        workflow: tuple(i for i, header in sorted(headers.items()) if words.search(header))
        for workflow, words in _GOVERNS.items()
    }
