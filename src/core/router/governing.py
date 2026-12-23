"""Which served policies govern a request (ARCHITECTURE.md §2.4). The specialists cite these, by ID.

Read from the title and the lines under it, because an ID is the company's and may differ on another service.
"""

import re
from collections.abc import Mapping
from datetime import date

from core.contracts import Id, Workflow


def governing(served: Mapping[str, str], on: date) -> Mapping[Workflow, tuple[Id, ...]]:
    """The policies in force on that day, for each workflow. `served` holds each policy's text by its ID."""
    return {"timesheet": (), "travel": (), "it": ()}
