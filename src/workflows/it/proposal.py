"""What the Access agent proposes for a ruling of the rules (ARCHITECTURE.md §4.4). Pure.

Every text here is a template. It holds IDs and levels, and never the words of an employee or a record.
"""

from dataclasses import dataclass
from typing import Literal

from core.contracts import CommentExtras, Id, ITDraft, ITFacts, Proposal, TicketExtras
from workflows.it.rules import Ruling, draft

ITProposal = Proposal[ITFacts, ITDraft]
COMMENT = "The requester asked about this access again in request {task_id}."
NEEDS_EDIT = " This ticket asks for read access, and the requester needs edit access."
SUMMARIES = {
    "access_request": (
        "{employee_id} needs {level} access to {resource_id}. "
        "Business reason: needed for the work described in request {task_id}."
    ),
    "incident": (
        "{employee_id} holds {level} access to {resource_id}, and it has stopped working. "
        "Business reason: needed for the work described in request {task_id}."
    ),
}


@dataclass(frozen=True, slots=True)
class Request:
    """Who asked, in which request, and the level they need."""

    task_id: Id
    employee_id: Id
    needed: Literal["read", "edit", "unknown"]


def propose(request: Request, ruling: Ruling) -> ITProposal:
    made = draft(ruling, request.employee_id)
    extras = _extras(request, made) if made else None
    return ITProposal(facts=ruling.facts, draft=made, write_extras=extras)


def _extras(request: Request, ticket: ITDraft) -> TicketExtras | CommentExtras:
    if ticket.existing_ticket:
        more = NEEDS_EDIT if (ticket.access_level, request.needed) == ("read", "edit") else ""
        return CommentExtras(text=COMMENT.format(task_id=request.task_id) + more)
    return TicketExtras(summary=_summary(request, ticket))


def _summary(request: Request, ticket: ITDraft) -> str:
    """Clause 7: the requester, the resource, the level and the business reason."""
    return SUMMARIES[ticket.ticket_type].format(
        employee_id=ticket.employee_id,
        level=ticket.access_level,
        resource_id=ticket.resource_id,
        task_id=request.task_id,
    )
