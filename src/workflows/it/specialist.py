"""The Access agent (ARCHITECTURE.md §4.4 step 3): what gather found, put to the rules."""

from collections.abc import Callable

from core.contracts import About, Id, ITIntent
from core.orchestration.handover import answer_pointer
from core.orchestration.registry import SpecialistInput
from core.ports.graph_store import EffectiveAccess, OpenTicket, OwnerQueue, TaskGraph, UnknownNode
from core.report.outcome import IN_FORCE
from workflows.it.cite import cite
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
        answered = checked(read_history, frame.intent.resource_mention or "", (answer,)) if answer else None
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
        ruling = settle(case, given.policy)
        said = tuple(claim.span for claim in claims)
        made = cite(
            graph, frame.task_id, records=ruling.cites, policies=_in_force(graph, policies), said=said
        )
        return propose(request, ruling).model_copy(update={"decisions": made})

    return propose_access


def _in_force(graph: TaskGraph, policies: tuple[Id, ...]) -> tuple[Id, ...]:
    return tuple(each for each in policies if graph.node(each).props.get("status") == IN_FORCE)


def _answer(graph: TaskGraph, task_id: Id) -> Said | None:
    """What the employee answered about this request, if they were asked."""
    try:
        pointer = graph.node(answer_pointer(About(type="task", id=task_id)))
    except UnknownNode:
        return None
    answer = graph.node(str(pointer.props["answer_id"]))
    return Said(source_id=answer.id, text=str(answer.props["text"]))
