"""The employee message (ARCHITECTURE.md §5.7)."""

from typing import Any

from core.contracts import NodeError, Outcome, Proposal, RouteDecision
from core.orchestration.registry import WorkflowSpec


BY_REASON: dict[str, str] = {}


def told(
    spec: WorkflowSpec[Any, Any],
    route: RouteDecision | None,
    proposal: Proposal[Any, Any] | None,
    error: NodeError | None,
    outcome: Outcome,
) -> str | None:
    raise NotImplementedError
