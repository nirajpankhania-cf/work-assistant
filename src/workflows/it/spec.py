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
TEMPLATES: Mapping[tuple[Action, str], str] = {
    ("submit", "pending_owner_approval"): (
        "I raised the access request you confirmed for {resource_id}. It is waiting for approval. "
        + _OWNER_NEXT
    ),
    ("submit", "open_service_desk"): (
        "I reported the access problem you confirmed for {resource_id}. The ticket is open. " + _DESK_NEXT
    ),
    ("update_existing", "pending_owner_approval"): (
        "You already have an open ticket for {resource_id}, so I added your request to it and raised no new "
        "one. " + _OWNER_NEXT
    ),
    ("update_existing", "open_service_desk"): (
        "You already have an open ticket for {resource_id}, so I added your request to it and raised no new "
        "one. " + _DESK_NEXT
    ),
    ("no_action", "no_request"): (
        "You already have the access you asked for on {resource_id}, so I raised no ticket. Please try to "
        "open it. If it does not open, tell me and I will report the problem."
    ),
    ("clarify", "draft"): (
        "I have not raised a ticket yet, because I could not settle what you need from your request and the "
        "records. Please tell me the exact name of the resource and if you need to read or to edit."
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
