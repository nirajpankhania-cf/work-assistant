"""What the Access agent proposes for a ruling of the rules (ARCHITECTURE.md §4.4). Pure.

Every text here is a template. It holds IDs and levels, and never the words of an employee or a record.
"""

from dataclasses import dataclass
from typing import Literal

from core.contracts import Id, ITDraft, ITFacts, Proposal, TicketExtras
from workflows.it.rules import Ruling, draft

ITProposal = Proposal[ITFacts, ITDraft]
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
    extras = TicketExtras(summary=_summary(request, made)) if made else None
    return ITProposal(facts=ruling.facts, draft=made, write_extras=extras)


def _summary(request: Request, ticket: ITDraft) -> str:
    """Clause 7: the requester, the resource, the level and the business reason."""
    return SUMMARIES[ticket.ticket_type].format(
        employee_id=ticket.employee_id,
        level=ticket.access_level,
        resource_id=ticket.resource_id,
        task_id=request.task_id,
    )
