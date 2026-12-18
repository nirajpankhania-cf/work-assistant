"""The Router's action table (ARCHITECTURE.md §4.1): how a task stands in, one action and one reason out.

Pure: no HTTP, model, clock, file or journal, and no plug-in is imported. A plug-in's rows are an argument.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from core.contracts import Action, Proposal, RouteDecision, RouteReason, WriteKind
from core.orchestration.registry import ActionRow

WRITES: Mapping[WriteKind, Action] = {
    "timesheet_create": "submit",
    "travel_create": "submit",
    "travel_amend": "amend",
    "ticket_create": "submit",
    "ticket_comment": "update_existing",
}


def decide(rows: Sequence[ActionRow], proposal: Proposal[Any, Any] | None) -> RouteDecision:
    return _planned(rows, proposal)


def _planned(rows: Sequence[ActionRow], proposal: Proposal[Any, Any] | None) -> RouteDecision:
    """The plug-in's first matching row. Whatever it raises ends here, unread."""
    if proposal is None:
        return _clarify("internal_failure")
    try:
        row = next(row for row in rows if row.when(proposal))
        planned = RouteDecision(action=row.action, reason=row.reason)
    except Exception:  # no row matches, a row raises, or its action and reason disagree
        return _clarify("internal_failure")
    extras = proposal.write_extras
    if planned.reason == "confirmed" and (extras is None or WRITES[extras.kind] != planned.action):
        return _clarify("internal_failure")  # the row names another write than the draft
    return planned


def _clarify(reason: RouteReason) -> RouteDecision:
    return RouteDecision(action="clarify", reason=reason)
