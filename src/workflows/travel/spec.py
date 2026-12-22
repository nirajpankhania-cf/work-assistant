"""The Travel plug-in, as the composition root registers it (ARCHITECTURE.md §2.5)."""

from collections.abc import Mapping

from core.contracts import (
    Action,
    FactPhrase,
    Id,
    MessageBrief,
    RouteDecision,
    TravelDraft,
    TravelFacts,
    TravelIntent,
)
from core.orchestration.registry import WorkflowSpec
from workflows.travel.declines import Declines
from workflows.travel.proposal import TravelProposal
from workflows.travel.quotes import Wait
from workflows.travel.rows import ROWS
from workflows.travel.specialist import specialist

_MANAGER_NEXT = "Your manager decides next. Nothing is approved or booked yet."
_EXCEPTION_NEXT = (
    "It is over the limit for that city, so it waits for exception approval. Nothing is approved or "
    "booked yet."
)
_UNCHANGED = (
    "You did not confirm the new terms for {trip}, so I left your existing request as it was. Nothing was "
    "changed, approved or booked."
)
TEMPLATES: Mapping[tuple[Action, str], str] = {
    ("submit", "pending_manager"): "I sent the request you confirmed for {trip}, with {estimate}. "
    + _MANAGER_NEXT,
    ("submit", "pending_exception_approval"): "I sent the request you confirmed for {trip}, with {estimate}. "
    + _EXCEPTION_NEXT,
    ("amend", "pending_manager"): "I updated your existing request for {trip}. It now has {estimate}. "
    + _MANAGER_NEXT,
    ("amend", "pending_exception_approval"): "I updated your existing request for {trip}. It now has "
    "{estimate}. " + _EXCEPTION_NEXT,
    ("no_action", "pending_manager"): _UNCHANGED,
    ("no_action", "pending_exception_approval"): _UNCHANGED,
    ("clarify", "draft"): (
        "I have not sent a travel request for {trip} yet, because I could not settle everything it needs. "
        "Nothing was sent, changed or booked. Please check the details of the trip with me."
    ),
}


def travel_spec(policies: tuple[Id, ...], wait: Wait) -> WorkflowSpec[TravelFacts, TravelDraft]:
    return WorkflowSpec(
        name="travel",
        intent_schema=TravelIntent,
        facts_schema=TravelFacts,
        draft_schema=TravelDraft,
        material_fields=frozenset(TravelDraft.model_fields),
        evidence_plan=(),  # `evidence` scans the calendar itself: it stops at the first window that fits
        get_allowlist=frozenset({"/v1/travel/quotes", "/v1/travel/requests/{id}/requote"}),
        specialist=specialist(policies, wait),
        write_kinds=frozenset({"travel_create", "travel_amend"}),
        action_rows=ROWS,
        decline_map=Declines(),
        brief_builder=_brief,
        message_templates=TEMPLATES,
        required_evidence=(
            frozenset({"Policy"}),
            frozenset({"CalendarEvent"}),
            frozenset({"Option"}),
            frozenset({"City"}),
        ),
    )


def _brief(route: RouteDecision, proposal: TravelProposal, state: str) -> MessageBrief:
    facts = proposal.facts
    trip = "your trip"
    if facts.depart_date and facts.return_date:
        trip += f" leaving on {facts.depart_date} and returning on {facts.return_date}"
    slots = [FactPhrase(slot="trip", phrase=trip)]
    if facts.estimate_usd is not None:
        slots.append(FactPhrase(slot="estimate", phrase=f"an estimate of USD {facts.estimate_usd}"))
    return MessageBrief(
        workflow="travel",
        action=route.action,
        workflow_state=state,
        slots=tuple(slots),
        required_slots=("trip",),
    )
