"""The rows the three plug-ins could register, and proposals for them. Test data: no plug-in is imported.

They show that the table can hold each workflow. The real rows belong to the plug-ins.
"""

from datetime import date, datetime
from typing import Any

from core import contracts as c
from core.orchestration.registry import ActionRow

type AnyProposal = c.Proposal[Any, Any]


def found(proposal: AnyProposal, *kinds: str) -> bool:
    return any(finding.kind in kinds for finding in proposal.findings)


def drafted(proposal: AnyProposal) -> bool:
    return proposal.draft is not None


IT_ROWS = (
    ActionRow(
        lambda p: found(p, "open_ticket") and drafted(p),
        "update_existing",
        "confirmed",
        ("pending_owner_approval", "open_service_desk"),
    ),
    ActionRow(lambda p: found(p, "resource_unresolved"), "clarify", "record_unresolved", ("draft",)),
    ActionRow(
        lambda p: found(p, "holds_access") and not drafted(p), "no_action", "already_held", ("no_request",)
    ),
    ActionRow(drafted, "submit", "confirmed", ("pending_owner_approval", "open_service_desk")),
)
TRAVEL_ROWS = (
    ActionRow(
        lambda p: found(p, "no_business_event", "no_suitable_option"),
        "clarify",
        "record_unresolved",
        ("draft",),
    ),
    ActionRow(
        lambda p: found(p, "pending_trip_request") and drafted(p),
        "amend",
        "confirmed",
        ("pending_manager", "pending_exception_approval"),
    ),
    ActionRow(
        lambda p: found(p, "pending_trip_request"),
        "no_action",
        "already_recorded",
        ("pending_manager", "pending_exception_approval"),
    ),
    ActionRow(drafted, "submit", "confirmed", ("pending_manager", "pending_exception_approval")),
)
TIMESHEET_ROWS = (
    ActionRow(
        lambda p: found(p, "existing_timesheet"),
        "no_action",
        "already_recorded",
        ("submitted_pending_manager",),
    ),
    ActionRow(drafted, "submit", "confirmed", ("submitted_pending_manager",)),
)

TICKET_FACTS = c.ITFacts(
    resource_id="R-1", access_level="edit", ticket_type="access_request", queue="Q-1", existing_ticket=""
)
NO_TICKET = c.ITFacts(
    resource_id="R-1", access_level="edit", ticket_type="none", queue="", existing_ticket=""
)


def finding(kind: Any, finding_id: str = "F-1", subject: str = "X-1") -> c.Finding:
    return c.Finding(finding_id=finding_id, agent="access", kind=kind, subject_id=subject, support=())


def ticket(existing: str = "", ticket_type: Any = "access_request", **fields: Any) -> AnyProposal:
    """An IT proposal with a draft: a new ticket, or a comment on an existing one."""
    draft = c.ITDraft(
        employee_id="E-1",
        ticket_type=ticket_type,
        resource_id="R-1",
        access_level="edit",
        queue="Q-1",
        existing_ticket=existing,
    )
    extras = c.CommentExtras(text="T-1") if existing else c.TicketExtras(summary="Access")
    return c.Proposal[Any, Any](facts=TICKET_FACTS, draft=draft, write_extras=extras, **fields)


def trip(request_id: str = "", **fields: Any) -> AnyProposal:
    draft = c.TravelDraft(
        employee_id="E-1",
        request_id=request_id,
        option_id="O-1",
        estimate_usd=500,
        charge_code="X-1",
        exception=False,
    )
    day = date(2026, 7, 6)
    facts = c.TravelFacts(
        request_ref=request_id,
        depart_date=day,
        return_date=day,
        option_id="O-1",
        estimate_usd=500,
        exception_required=False,
        charge_code="X-1",
    )
    extras = (
        c.AmendmentExtras(justification="New price")
        if request_id
        else c.TripExtras(
            origin_city="A", destination_city="B", depart_date=day, return_date=day, justification="Meeting"
        )
    )
    return c.Proposal[Any, Any](facts=facts, draft=draft, write_extras=extras, **fields)


def nothing_drafted(**fields: Any) -> AnyProposal:
    return c.Proposal[Any, Any](facts=NO_TICKET, **fields)


def need(reason: Any, field: Any = None) -> c.QuestionNeed:
    return c.QuestionNeed(about=c.About(type="task", id="T-1"), reason=reason, field=field)


def framed(intent: Any, task_id: str = "T-1") -> c.RequestFrame:
    """The Router's reading of a request that asks for `intent`."""
    received = datetime(2026, 7, 6, 9)
    return c.RequestFrame(
        task_id=task_id, employee_id="E-1", received_at=received, as_of=received.date(), intent=intent
    )
