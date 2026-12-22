"""The Access agent (ARCHITECTURE.md §4.4 step 3): what gather found, put to the rules."""

from collections.abc import Callable

from core.contracts import About, Id, ITIntent
from core.orchestration.handover import answer_pointer
from core.orchestration.registry import SpecialistInput
from core.ports.graph_store import EffectiveAccess, OpenTicket, OwnerQueue, TaskGraph, UnknownNode
from workflows.it.evidence import HistoryReader, Said, checked, found_for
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
        answer = _answer(graph, frame.task_id)
        answered = checked(read_history, (answer,)) if answer else None
        claims = [claim for claim in (answered, found.claim) if claim]  # the newest word first
        stated = [claim.history for claim in claims if claim.history != "unknown"]
        history = stated[0] if stated else frame.intent.history
        # Clause 3: the owner on the date of the request, not on the day of the run.
        owners = graph.query(OwnerQueue(resource_id=resource_id, request_date=frame.received_at.date()))
        case = Case(
            resource_id=resource_id,
            needed=frame.intent.level,
            history=history,
            access=graph.query(EffectiveAccess(resource_id=resource_id)),
            tickets=graph.query(OpenTicket(resource_id=resource_id)),
            owner=owners[0] if owners else None,
            asked=answer is not None,
        )
        return propose(request, settle(case, given.policy))

    return propose_access


def _answer(graph: TaskGraph, task_id: Id) -> Said | None:
    """What the employee answered about this request, if they were asked."""
    try:
        pointer = graph.node(answer_pointer(About(type="task", id=task_id)))
    except UnknownNode:
        return None
    answer = graph.node(str(pointer.props["answer_id"]))
    return Said(source_id=answer.id, text=str(answer.props["text"]))
