"""The IT access plug-in, as the composition root registers it (ARCHITECTURE.md §2.5)."""

from collections.abc import Mapping

from core.contracts import (
    Action,
    FactPhrase,
    Id,
    ITDraft,
    ITFacts,
    ITIntent,
    MessageBrief,
    RouteDecision,
)
from core.orchestration.registry import WorkflowSpec
from workflows.it.evidence import HistoryReader
from workflows.it.proposal import ITProposal
from workflows.it.rows import ROWS
from workflows.it.specialist import specialist

_OWNER_NEXT = "The owner of that resource decides next, and nothing has been granted yet."
_DESK_NEXT = "The service desk works on it next, and it is not fixed yet."
_ADDED = (
    "You already had an open ticket for {resource}, so I added your request to it and raised no new one. "
)
TEMPLATES: Mapping[tuple[Action, str], str] = {
    ("submit", "pending_owner_approval"): (
        "I raised the request you confirmed for access to {resource}. It is waiting for approval from the "
        "owner of that resource, who decides next. Nothing has been granted yet."
    ),
    ("submit", "open_service_desk"): (
        "As you confirmed, I reported your access problem with {resource}. The ticket is open. " + _DESK_NEXT
    ),
    ("update_existing", "pending_owner_approval"): _ADDED + _OWNER_NEXT,
    ("update_existing", "open_service_desk"): _ADDED + _DESK_NEXT,
    ("no_action", "no_request"): (
        "You already have the access you asked for to {resource}, so I did not raise a ticket. Please try "
        "opening it. If it will not open, tell me and I will report the problem."
    ),
    ("clarify", "draft"): (
        "I have not raised a ticket yet, because I could not work out what you need from your request and "
        "the records. Can you tell me the exact name of the resource, and if you need to read it or edit it?"
    ),
}


def it_spec(policies: tuple[Id, ...], read_history: HistoryReader) -> WorkflowSpec[ITFacts, ITDraft]:
    return WorkflowSpec(
        name="it",
        intent_schema=ITIntent,
        facts_schema=ITFacts,
        draft_schema=ITDraft,
        material_fields=frozenset(ITDraft.model_fields),
        evidence_plan=(),  # `evidence` reads the messages itself: it needs their IDs (D-54)
        get_allowlist=frozenset(),
        specialist=specialist(policies, read_history),
        write_kinds=frozenset({"ticket_create", "ticket_comment"}),
        action_rows=ROWS,
        decline_map={},  # no second draft is made, so why a draft was declined changes nothing
        brief_builder=_brief,
        message_templates=TEMPLATES,
        required_evidence=(frozenset({"Policy"}), frozenset({"Resource"}), frozenset({"Message", "Answer"})),
    )


def _brief(route: RouteDecision, proposal: ITProposal, state: str) -> MessageBrief:
    named = proposal.facts.resource_id
    slots = (FactPhrase(slot="resource", phrase=named),) if named else ()
    required = tuple(slot.slot for slot in slots)
    return MessageBrief(
        workflow="it", action=route.action, workflow_state=state, slots=slots, required_slots=required
    )
