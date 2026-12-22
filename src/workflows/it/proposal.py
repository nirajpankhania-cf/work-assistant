"""What the Access agent proposes for a ruling of the rules (ARCHITECTURE.md §4.4). Pure.

Every text here is a template. It holds IDs and levels, and never the words of an employee or a record.
"""

from dataclasses import dataclass
from typing import Literal

from core.contracts import Id, ITDraft, ITFacts, Proposal, TicketExtras
from workflows.it.rules import Ruling, draft

ITProposal = Proposal[ITFacts, ITDraft]


@dataclass(frozen=True, slots=True)
class Request:
    """Who asked, in which request, and the level they need."""

    task_id: Id
    employee_id: Id
    needed: Literal["read", "edit", "unknown"]


def propose(request: Request, ruling: Ruling) -> ITProposal:
    made = draft(ruling, request.employee_id)
    extras = TicketExtras(summary="Access ticket") if made else None
    return ITProposal(facts=ruling.facts, draft=made, write_extras=extras)
