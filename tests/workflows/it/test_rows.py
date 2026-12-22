"""The IT rows under the kernel's real action table. Every value is invented."""

from typing import Any

from core import contracts as c
from core.router.decide import decide
from workflows.it.proposal import ITProposal
from workflows.it.rows import ROWS


def _finding(kind: Any) -> c.Finding:
    return c.Finding(finding_id="F-1", agent="access", kind=kind, subject_id="X-1", support=())


def _proposal(*kinds: str, existing: str | None = None) -> ITProposal:
    """With a draft when `existing` is given: empty for a new ticket, or the ticket to comment on."""
    findings = tuple(_finding(kind) for kind in kinds)
    if existing is None:
        nothing = c.ITFacts(
            resource_id="RES-A", access_level="edit", ticket_type="none", queue="", existing_ticket=""
        )
        return ITProposal(facts=nothing, findings=findings)
    ticket = {
        "ticket_type": "access_request",
        "resource_id": "RES-A",
        "access_level": "edit",
        "queue": "Q",
        "existing_ticket": existing,
    }
    return ITProposal(
        facts=c.ITFacts.model_validate(ticket),
        draft=c.ITDraft.model_validate({**ticket, "employee_id": "E-7"}),
        write_extras=c.CommentExtras(text="Again") if existing else c.TicketExtras(summary="Access"),
        findings=findings,
    )


def _route(proposal: ITProposal) -> tuple[str, str]:
    decided = decide(ROWS, proposal)
    return decided.action, decided.reason


# ---------- rows ----------
def test_rows_drafted_ticket_is_submitted() -> None:
    assert _route(_proposal(existing="")) == ("submit", "confirmed")


def test_rows_comment_on_an_open_ticket_updates_it() -> None:
    assert _route(_proposal("open_ticket", existing="TK-1")) == ("update_existing", "confirmed")


def test_rows_access_held_with_nothing_drafted_needs_no_action() -> None:
    assert _route(_proposal("holds_access")) == ("no_action", "already_held")


def test_rows_access_held_with_an_incident_drafted_is_submitted() -> None:
    assert _route(_proposal("holds_access", existing="")) == ("submit", "confirmed")


def test_rows_unresolved_resource_goes_back_to_the_employee() -> None:
    assert _route(_proposal("resource_unresolved")) == ("clarify", "record_unresolved")
