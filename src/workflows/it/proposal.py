"""What the Access agent proposes for a ruling of the rules (ARCHITECTURE.md §4.4). Pure.

Every text here is a template. It holds IDs and levels, and never the words of an employee or a record.
"""

from dataclasses import dataclass
from typing import Literal

from core.contracts import (
    About,
    CommentExtras,
    Finding,
    Id,
    ITDraft,
    ITFacts,
    Proposal,
    QuestionNeed,
    TicketExtras,
)
from workflows.it.rules import Ruling, draft

ITProposal = Proposal[ITFacts, ITDraft]
Kind = Literal["open_ticket", "holds_access", "resource_unresolved"]
# Labels and values, not sentences. The privacy scan takes six words in a row from someone else's message for
# a quote of it (D-57), and people do write "needs edit access to" about the same resource (D-66).
COMMENT = "Asked again, in request {task_id}."
NEEDS_EDIT = " Ticket level: read. Needed now: edit access."
SUMMARIES = {
    "access_request": (
        "New access. Requester: {employee_id}. Level: {level}. Resource: {resource_id}. "
        "Business reason: work described in request {task_id}."
    ),
    "incident": (
        "Access held, not working. Requester: {employee_id}. Level: {level}. Resource: {resource_id}. "
        "Business reason: work described in request {task_id}."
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
    return ITProposal(
        facts=ruling.facts,
        draft=made,
        write_extras=extras,
        needs=_needs(request, ruling),
        findings=_findings(request, ruling),
    )


def unresolved(request: Request) -> ITProposal:
    """No resource, or more than one, fits the words of the request (clause 1). None is guessed."""
    level = None if request.needed == "unknown" else request.needed
    facts = ITFacts(resource_id="", access_level=level, ticket_type="none", queue="", existing_ticket="")
    return ITProposal(facts=facts, findings=(_finding(request, "resource_unresolved", request.task_id),))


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


def _needs(request: Request, ruling: Ruling) -> tuple[QuestionNeed, ...]:
    about = About(type="task", id=request.task_id)
    if ruling.open_point == "history_unknown":
        told = (("resource_id", ruling.facts.resource_id),)
        return (QuestionNeed(about=about, reason="history_unknown", field=None, template_vars=told),)
    if ruling.open_point == "which_record":
        records = (("records", ", ".join(ruling.cites[1:])),)
        return (QuestionNeed(about=about, reason="which_record", field=None, template_vars=records),)
    return ()


def _findings(request: Request, ruling: Ruling) -> tuple[Finding, ...]:
    if ruling.result == "update_ticket":
        return (_finding(request, "open_ticket", ruling.facts.existing_ticket),)
    if ruling.result in ("nothing_to_do", "incident"):
        resource_id, *grants = ruling.cites
        return (_finding(request, "holds_access", resource_id, tuple(grants)),)
    if ruling.open_point in ("level", "owner"):
        return (_finding(request, "resource_unresolved", ruling.facts.resource_id),)
    return ()


def _finding(request: Request, kind: Kind, subject: Id, support: tuple[Id, ...] = ()) -> Finding:
    finding_id = f"{request.task_id}:{kind}"
    return Finding(finding_id=finding_id, agent="access", kind=kind, subject_id=subject, support=support)
