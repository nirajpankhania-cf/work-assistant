"""The Router's action table (ARCHITECTURE.md §4.1): how a task stands in, one action and one reason out.

Pure: no HTTP, model, clock, file or journal, and no plug-in is imported. A plug-in's rows are an argument.
"""

from collections.abc import Sequence
from typing import Any

from core.contracts import Proposal, RouteDecision
from core.orchestration.registry import ActionRow


def decide(rows: Sequence[ActionRow], proposal: Proposal[Any, Any] | None) -> RouteDecision:
    if proposal is not None:
        for row in rows:
            if row.when(proposal):
                return RouteDecision(action=row.action, reason=row.reason)
    raise NotImplementedError
