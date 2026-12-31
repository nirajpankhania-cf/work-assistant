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
from core.report import wording
from workflows.travel.declines import Declines
from workflows.travel.proposal import TravelProposal
from workflows.travel.quotes import Wait
from workflows.travel.rows import ROWS
from workflows.travel.specialist import specialist

_MANAGER_NEXT = "It is with your manager now. Nothing is approved or booked yet."
_EXCEPTION_NEXT = (
    "The cost is over the limit for that city, so it now waits for exception approval. Nothing is approved "
    "or booked yet."
)
_SENT = "I sent the travel request you confirmed for {trip}, with {estimate}. "
_UPDATED = "I updated the travel request you already had for {trip}. It now has {estimate}. "
_UNCHANGED = (
    "You did not confirm the new terms for {trip}, so I left the request you already have as it was. "
)
_STILL_MANAGER = (
    "When I last checked, it was still waiting for your manager to decide, and nothing was approved or "
    "booked."
)
_STILL_EXCEPTION = (
    "When I last checked, it was still waiting for exception approval, and nothing was approved or booked."
)
TEMPLATES: Mapping[tuple[Action, str], str] = {
    ("submit", "pending_manager"): _SENT + _MANAGER_NEXT,
    ("submit", "pending_exception_approval"): _SENT + _EXCEPTION_NEXT,
    ("amend", "pending_manager"): _UPDATED + _MANAGER_NEXT,
    ("amend", "pending_exception_approval"): _UPDATED + _EXCEPTION_NEXT,
    ("no_action", "pending_manager"): _UNCHANGED + _STILL_MANAGER,
    ("no_action", "pending_exception_approval"): _UNCHANGED + _STILL_EXCEPTION,
    ("clarify", "draft"): (
        "I have not sent a travel request for {trip} yet, because I could not settle everything it needs. "
        "Nothing was sent, changed or booked. Can you go through the details of the trip with me?"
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
        out, back = facts.depart_date, facts.return_date
        if out == back:
            trip = f"your day trip on {wording.day(out)}"
        else:
            trip += f" leaving on {wording.day(out, back)} and returning on {wording.day(back, out)}"
    slots = [FactPhrase(slot="trip", phrase=trip)]
    if facts.estimate_usd is not None:
        slots.append(FactPhrase(slot="estimate", phrase=f"an estimate of USD {facts.estimate_usd:,}"))
    return MessageBrief(
        workflow="travel",
        action=route.action,
        workflow_state=state,
        slots=tuple(slots),
        required_slots=("trip",),
    )
