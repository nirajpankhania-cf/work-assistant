"""The Router's action table (ARCHITECTURE.md §4.1): how a task stands in, one action and one reason out.

Pure: no HTTP, model, clock, file or journal, and no plug-in is imported. A plug-in's rows are an argument.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from core.agents.liaison import BudgetReached, Closed, NotShown, SecondDraftRefused
from core.contracts import (
    Action,
    Declined,
    MissingItem,
    NodeError,
    Proposal,
    RouteDecision,
    RouteReason,
    WriteKind,
    WriteResult,
)
from core.guards.preflight import Refused
from core.orchestration.registry import ActionRow

WRITES: Mapping[WriteKind, Action] = {
    "timesheet_create": "submit",
    "travel_create": "submit",
    "travel_amend": "amend",
    "ticket_create": "submit",
    "ticket_comment": "update_existing",
}


@dataclass(frozen=True, slots=True)
class WriteEnded:
    kind: (
        WriteKind  # of the sealed draft. A proposal made again after a crash can already see the new record.
    )
    result: WriteResult


# How the task stands when it is routed. None: the specialist has proposed, and nothing has stopped it.
Event = (
    NodeError
    | Refused  # by a check before the first confirmation
    | Declined
    | SecondDraftRefused
    | BudgetReached
    | Closed
    | NotShown
    | None
)


def decide(
    rows: Sequence[ActionRow], proposal: Proposal[Any, Any] | None, event: Event = None
) -> RouteDecision:
    if missing := _missing(proposal, event):
        return RouteDecision(action="clarify", reason="blocked", missing=missing)
    planned = _planned(rows, proposal)
    if isinstance(event, Declined) and event.reading == "withholds" and planned.action == "amend":
        return RouteDecision(action="no_action", reason="withheld")
    if event is not None:
        return _clarify(_stopped(event))
    return planned


def _stopped(
    event: NodeError | Refused | Declined | SecondDraftRefused | BudgetReached | Closed | NotShown,
) -> RouteReason:
    match event:
        case NodeError(kind="dependency_down") | Closed(kind="no_response"):
            return "dependency_down"
        case NodeError(kind="timeout"):
            return "time_limit"
        case BudgetReached() | Closed():  # Closed: the service's own cap
            return "budget_spent"
        case Declined(reading="not_ready"):
            return "not_ready"
        case Declined() | SecondDraftRefused():
            return "declined"
        case NodeError() | Refused() | NotShown():
            return "internal_failure"


def _missing(proposal: Proposal[Any, Any] | None, event: Event) -> tuple[MissingItem, ...]:
    if proposal is None:
        return ()
    if isinstance(event, NodeError) or event == Closed(kind="no_response"):
        return proposal.blockers  # the question may not have reached the employee, so its item is not settled
    unsettled = (need.field for need in proposal.needs if need.field is not None)
    return tuple(dict.fromkeys((*proposal.blockers, *unsettled)))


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
