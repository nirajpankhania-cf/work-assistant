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
    HashMismatch,
    Id,
    ITDraft,
    ITIntent,
    MissingItem,
    NodeError,
    Proposal,
    RequestFrame,
    RouteDecision,
    RouteReason,
    TravelIntent,
    WriteKind,
    WriteResult,
)
from core.guards.preflight import Refused
from core.orchestration.registry import ActionRow
from core.write_boundary import Refusal

WRITES: Mapping[WriteKind, Action] = {
    "timesheet_create": "submit",
    "travel_create": "submit",
    "travel_amend": "amend",
    "ticket_create": "submit",
    "ticket_comment": "update_existing",
}
# The findings that can lead to an action the request alone did not suggest.
_CAUSES: Mapping[Action, frozenset[str]] = {
    "update_existing": frozenset({"open_ticket"}),
    "amend": frozenset({"pending_trip_request"}),
    "no_action": frozenset({"holds_access", "pending_trip_request", "existing_timesheet"}),
}


@dataclass(frozen=True, slots=True)
class NotCovered:
    """The frame says no plug-in works on the request (RequestFrame.unsupported, D-30).

    `unclear`: what is asked could not be told, so the employee is asked to say it again. Any other case is
    a request the pilot does not cover.
    """

    unclear: bool = False


@dataclass(frozen=True, slots=True)
class WriteEnded:
    # Of the sealed draft. A proposal made again after a crash can already see the new record.
    kind: WriteKind
    result: WriteResult


Stopped = (
    NotCovered
    | NodeError
    | Refused  # by a check before the first confirmation
    | Declined
    | SecondDraftRefused
    | BudgetReached
    | Closed
    | NotShown
    | HashMismatch
    | WriteEnded
)
# How the task stands when it is routed. None: the specialist has proposed, and nothing has stopped it.
Event = Stopped | None


def first_action(frame: RequestFrame) -> Action:
    """The action that the request alone suggests, before any record is read."""
    asks_for_a_change = isinstance(frame.intent, TravelIntent) and frame.intent.kind == "change"
    return "amend" if asks_for_a_change else "submit"


def became_incident(frame: RequestFrame, proposal: Proposal[Any, Any], *, answered: bool) -> Id | None:
    """The finding that turned a request for access into the report of a fault. None: nothing did.

    The ticket itself is still sent as `submit`, so the action does not show this change.
    `answered`: the employee has answered a question about the request. It was asked because the records left
    the ticket open, so the answer is the cause and no finding is.
    """
    intent, ticket = frame.intent, proposal.draft
    if not isinstance(ticket, ITDraft) or ticket.ticket_type != "incident":
        return None
    if answered:
        return None
    if not isinstance(intent, ITIntent) or intent.history == "worked_before":  # the request says so itself
        return None
    return _found(proposal, frozenset({"holds_access"}))


def decide(
    rows: Sequence[ActionRow],
    proposal: Proposal[Any, Any] | None,
    event: Event = None,
    first: Action | None = None,
) -> RouteDecision:
    """Total: every task gets one decision. `first` is the action the request alone suggested."""
    decided = _decide(rows, proposal, event)
    if proposal is None or first is None or decided.action == first or decided.reason == "unsupported":
        return decided
    cause = _found(proposal, _CAUSES.get(decided.action, frozenset()))
    if cause is None:
        return decided
    return RouteDecision(
        action=decided.action, reason=decided.reason, changed_from=first, changed_by_finding=cause
    )


def _found(proposal: Proposal[Any, Any], kinds: frozenset[str]) -> Id | None:
    return next((finding.finding_id for finding in proposal.findings if finding.kind in kinds), None)


def _decide(rows: Sequence[ActionRow], proposal: Proposal[Any, Any] | None, event: Event) -> RouteDecision:
    if told := _already_told(event):
        return told
    if isinstance(event, NotCovered):
        if event.unclear:
            return _clarify("record_unresolved")
        return RouteDecision(action="no_action", reason="unsupported")
    if missing := _missing(proposal, event):
        return RouteDecision(action="clarify", reason="blocked", missing=missing)
    planned = _planned(rows, proposal)
    if isinstance(event, Declined) and event.reading == "withholds" and planned.action == "amend":
        return RouteDecision(action="no_action", reason="withheld")
    if event is not None:
        return _clarify(_stopped(event))
    if proposal is not None and proposal.needs:  # asked, and the answer settled nothing
        history = any(need.reason == "history_unknown" for need in proposal.needs)
        return _clarify("history_unsettled" if history else "record_unresolved")
    return planned


def _already_told(event: Event) -> RouteDecision | None:
    """The employee's yes is journaled, and perhaps a write. Nothing a later proposal says changes that."""
    match event:
        case WriteEnded(kind=kind, result=WriteResult(status="written" | "recovered")):
            return RouteDecision(action=WRITES[kind], reason="confirmed")
        case WriteEnded(result=WriteResult(status="uncertain")):
            return _clarify("write_uncertain")
        case HashMismatch() | WriteEnded(result=Refusal(reason="hash_mismatch")):
            return _clarify("hash_mismatch")
    return None


def _stopped(event: Stopped) -> RouteReason:
    match event:
        case WriteEnded(result=Refusal(reason="writes_disabled" | "no_writes")):
            return "writes_disabled"
        case WriteEnded(result=Refusal(reason="listing_unavailable" | "quotes_unavailable")):
            return "dependency_down"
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
        case NodeError() | Refused() | NotShown() | HashMismatch() | WriteEnded() | NotCovered():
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
