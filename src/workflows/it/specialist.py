"""The Access agent (ARCHITECTURE.md §4.4 step 3): what gather found, put to the rules."""

from collections.abc import Callable

from core.contracts import Id, ITIntent
from core.orchestration.registry import SpecialistInput
from core.ports.graph_store import EffectiveAccess, OpenTicket, OwnerQueue
from workflows.it.evidence import HistoryReader, found_for
from workflows.it.proposal import ITProposal, Request, propose, unresolved
from workflows.it.rules import Case, settle


def specialist(
    policies: tuple[Id, ...], read_history: HistoryReader
) -> Callable[[SpecialistInput], ITProposal]:
    """`policies` are the IDs of the policies that govern an access request, as the caller read them."""

    def propose_access(given: SpecialistInput) -> ITProposal:
        frame, graph = given.frame, given.graph
        assert isinstance(frame.intent, ITIntent)
        request = Request(frame.task_id, frame.employee_id, frame.intent.level)
        found = found_for(graph, frame.task_id)
        resource_id = found.resource_id
        if resource_id is None:
            return unresolved(request)
        stated = found.claim.history if found.claim else "unknown"
        history = stated if stated != "unknown" else frame.intent.history
        # Clause 3: the owner on the date of the request, not on the day of the run.
        owners = graph.query(OwnerQueue(resource_id=resource_id, request_date=frame.received_at.date()))
        case = Case(
            resource_id=resource_id,
            needed=frame.intent.level,
            history=history,
            access=graph.query(EffectiveAccess(resource_id=resource_id)),
            tickets=graph.query(OpenTicket(resource_id=resource_id)),
            owner=owners[0] if owners else None,
        )
        return propose(request, settle(case, given.policy))

    return propose_access
