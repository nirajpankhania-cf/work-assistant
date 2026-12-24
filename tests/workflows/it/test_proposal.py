"""What the IT plug-in proposes for each ruling. Every value is invented."""

from datetime import time
from typing import Any

import pytest

from core import contracts as c
from core.gateway.airlock import Register
from core.gateway.egress import scan
from core.ports.graph_store import AccessRow, OwnerRow, TicketRow
from workflows.it.proposal import Request, propose, unresolved
from workflows.it.rules import Case, Ruling, settle

POLICY = c.PolicyParams(
    limit_usd_by_tier=(),
    same_day_departure_from=time(12),
    same_day_return_until=time(16),
    arrival_buffer_minutes=0,
    departure_buffer_minutes=0,
    service_desk_queue="Desk",
)
REQUEST = Request(task_id="T-7", employee_id="E-7", needed="edit")
OWNER = OwnerRow(queue="Owner queue", owner_id="E-OWNER")
GRANT = AccessRow(level="edit", source_id="GRANT-E")


def _ticket(ticket_id: str, level: Any = "edit") -> TicketRow:
    return TicketRow(
        ticket_id=ticket_id, ticket_type="access_request", access_level=level, queue="Q", state="open"
    )


def _ruling(**known: Any) -> Ruling:
    """Edit needed and not held, no ticket, with an owner."""
    given = {"resource_id": "RES-A", "needed": "edit", "history": "unknown", "owner": OWNER, **known}
    return settle(Case(**given), POLICY)


# ---------- a new ticket ----------
def test_propose_access_not_held_gives_the_drafted_ticket() -> None:
    assert propose(REQUEST, _ruling()).draft == c.ITDraft(
        employee_id="E-7",
        ticket_type="access_request",
        resource_id="RES-A",
        access_level="edit",
        queue="Owner queue",
        existing_ticket="",
    )


def test_propose_ticket_summary_states_what_the_policy_asks_for() -> None:
    # Clause 7. The business reason is a fixed line, because no words of the employee may leave.
    extras = propose(REQUEST, _ruling()).write_extras

    assert isinstance(extras, c.TicketExtras)
    assert [word for word in ("E-7", "RES-A", "edit", "T-7") if word not in extras.summary] == []


# ---------- an open ticket ----------
def test_propose_open_ticket_gives_a_comment_that_names_the_request() -> None:
    # The name is how a comment whose acknowledgment was lost is found again.
    extras = propose(REQUEST, _ruling(tickets=(_ticket("TK-1"),))).write_extras

    assert isinstance(extras, c.CommentExtras)
    assert "T-7" in extras.text


def test_propose_comment_on_a_read_ticket_says_that_edit_is_needed() -> None:
    # A comment does not raise the ticket's level, so its text has to say so (D-45).
    extras = propose(REQUEST, _ruling(tickets=(_ticket("TK-1", "read"),))).write_extras

    assert isinstance(extras, c.CommentExtras)
    assert "edit access" in extras.text


def test_propose_comment_on_an_edit_ticket_asks_for_no_other_level() -> None:
    extras = propose(REQUEST, _ruling(tickets=(_ticket("TK-1"),))).write_extras

    assert isinstance(extras, c.CommentExtras)
    assert "edit access" not in extras.text


def test_propose_open_ticket_is_a_finding_about_that_ticket() -> None:
    findings = propose(REQUEST, _ruling(tickets=(_ticket("TK-1"),))).findings

    assert [(each.kind, each.subject_id) for each in findings] == [("open_ticket", "TK-1")]


# ---------- the words of a ticket and the privacy scan ----------
# Six words in a row from someone else's message block a ticket (D-57), so a ticket is not worded as people write.
READ_TICKET, EDIT_TICKET = _ticket("TK-1", "read"), _ticket("TK-1")
SAID_BY_OTHERS = {
    "asks for the same": ("Hi, one more person needs edit access to RES-A. Can you help?", {}),
    "names the employee": ("Did you see that E-7 needs edit access to RES-A?", {}),
    "says it broke": (
        "Kit holds edit access to RES-A, and it has stopped working since Monday.",
        {"access": (GRANT,), "history": "worked_before"},
    ),
    "asked again": (
        "The requester asked about this access again, please have a look.",
        {"tickets": (EDIT_TICKET,)},
    ),
    "asks for another level": (
        "This ticket asks for read access, and the requester needs edit access.",
        {"tickets": (READ_TICKET,)},
    ),
}


@pytest.mark.parametrize(("said", "known"), SAID_BY_OTHERS.values(), ids=SAID_BY_OTHERS)
def test_propose_words_of_a_ticket_are_not_those_of_a_message_about_the_same_thing(
    said: str, known: dict[str, Any]
) -> None:
    register = Register()
    register.add(said)

    extras = propose(REQUEST, _ruling(**known)).write_extras

    assert extras is not None
    assert scan(extras.model_dump(mode="json"), register) == ()


# ---------- access that is held ----------
def test_propose_access_never_used_reports_only_that_it_is_held() -> None:
    # D-49: an open_ticket finding would make the Reporter name a ticket nobody touched.
    ruling = _ruling(access=(GRANT,), history="never_tried", tickets=(_ticket("TK-1"),))

    findings = propose(REQUEST, ruling).findings

    assert [(each.kind, each.subject_id, each.support) for each in findings] == [
        ("holds_access", "RES-A", ("GRANT-E",))
    ]


def test_propose_access_never_used_drafts_nothing() -> None:
    assert propose(REQUEST, _ruling(access=(GRANT,), history="never_tried")).draft is None


def test_propose_access_that_stopped_working_is_reported_as_held() -> None:
    findings = propose(REQUEST, _ruling(access=(GRANT,), history="worked_before")).findings

    assert [each.kind for each in findings] == ["holds_access"]


# ---------- what only the employee can say ----------
@pytest.mark.parametrize("asked", [False, True], ids=["not asked yet", "asked and not settled"])
def test_propose_unknown_history_needs_one_question_about_the_request(asked: bool) -> None:
    # The need stays after an answer that settled nothing: the kernel does not ask twice, and ends the task.
    needs = propose(REQUEST, _ruling(access=(GRANT,), asked=asked)).needs

    assert needs == (
        c.QuestionNeed(
            about=c.About(type="task", id="T-7"),
            reason="history_unknown",
            field=None,
            template_vars=(("resource_id", "RES-A"),),
        ),
    )


def test_propose_several_tickets_asks_which_is_meant() -> None:
    both = (_ticket("TK-1", "read"), _ticket("TK-2", "read"))

    [need] = propose(REQUEST, _ruling(tickets=both)).needs

    assert (need.reason, need.template_vars) == ("which_record", (("records", "TK-1, TK-2"),))


# ---------- what nobody can settle now ----------
@pytest.mark.parametrize("unknown", [{"needed": "unknown"}, {"owner": None}], ids=["the level", "the owner"])
def test_propose_no_level_or_owner_is_an_unresolved_resource(unknown: dict[str, Any]) -> None:
    findings = propose(REQUEST, _ruling(**unknown)).findings

    assert [(each.kind, each.subject_id) for each in findings] == [("resource_unresolved", "RES-A")]


def test_unresolved_request_keeps_the_level_and_names_no_resource() -> None:
    proposal = unresolved(REQUEST)

    assert proposal.facts == c.ITFacts(
        resource_id="", access_level="edit", ticket_type="none", queue="", existing_ticket=""
    )
    assert [(each.kind, each.subject_id) for each in proposal.findings] == [("resource_unresolved", "T-7")]
