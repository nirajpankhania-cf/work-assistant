"""The IT access rules, against AQ-IT-ACCESS-2026. Each test names the clause it checks.

Clauses of AQ-IT-ACCESS-2026, numbered as the policy numbers them:
  C2 effective access   C3 new access   C4 access that stopped working   C5 access never tried
  C6 existing tickets
C1 (which resource) and C7 (ticket text) are not rules over these facts.
Every value below is invented. None comes from the development data.
"""

from datetime import time
from typing import Any, get_args

import pytest

from core import contracts as c
from core.ports.graph_store import AccessRow, OwnerRow, TicketRow
from workflows.it.rules import Case, Ruling, draft, settle

POLICY = c.PolicyParams(
    limit_usd_by_tier=(),
    same_day_departure_from=time(12),
    same_day_return_until=time(16),
    arrival_buffer_minutes=0,
    departure_buffer_minutes=0,
    service_desk_queue="Desk",
)
RESOURCE = "RES-A"
OWNER = OwnerRow(queue="Owner queue", owner_id="E-OWNER")
READ = AccessRow(level="read", source_id="GROUP-R")
EDIT = AccessRow(level="edit", source_id="GRANT-E")


def _case(**known: Any) -> Case:
    """Nothing held, no ticket, read needed, with an owner."""
    return Case(**{"resource_id": RESOURCE, "needed": "read", "history": "unknown", "owner": OWNER, **known})


def _facts(level: Any, ticket_type: Any = "none", queue: str = "", existing: str = "") -> c.ITFacts:
    return c.ITFacts(
        resource_id=RESOURCE,
        access_level=level,
        ticket_type=ticket_type,
        queue=queue,
        existing_ticket=existing,
    )


# ---------- C3: access not held ----------
def test_access_not_held_is_requested_from_the_owners_queue() -> None:
    assert settle(_case(), POLICY) == Ruling(
        "access_request", _facts("read", "access_request", "Owner queue"), cites=(RESOURCE,)
    )


def test_read_held_does_not_cover_a_need_for_edit() -> None:
    ruling = settle(_case(needed="edit", access=(READ,)), POLICY)

    assert (ruling.result, ruling.facts.access_level) == ("access_request", "edit")


# ---------- C2 and C5: access held and never used ----------
@pytest.mark.parametrize("history", ["never_tried", "never_had"])
@pytest.mark.parametrize(
    ("needed", "held"),
    [("read", READ), ("edit", EDIT), ("read", EDIT)],
    ids=["read covers read", "edit covers edit", "edit covers read"],
)
def test_access_held_and_never_used_needs_no_ticket(needed: str, held: AccessRow, history: str) -> None:
    assert settle(_case(needed=needed, access=(held,), history=history), POLICY) == Ruling(
        "nothing_to_do", _facts(needed), cites=(RESOURCE, held.source_id)
    )


def test_only_the_grants_that_cover_the_need_are_cited() -> None:
    ruling = settle(_case(needed="edit", access=(EDIT, READ, EDIT), history="never_tried"), POLICY)

    assert ruling.cites == (RESOURCE, "GRANT-E")


# ---------- C4: access held that stopped working ----------
def test_held_access_that_worked_before_is_an_incident_for_the_service_desk() -> None:
    assert settle(_case(access=(READ,), history="worked_before"), POLICY) == Ruling(
        "incident", _facts("read", "incident", "Desk"), cites=(RESOURCE, "GROUP-R")
    )


# ---------- held, and the history is not known ----------
def test_held_access_with_unknown_history_asks_the_employee() -> None:
    assert settle(_case(access=(READ,)), POLICY) == Ruling(
        "ask", _facts("read"), cites=(RESOURCE, "GROUP-R"), open_point="history_unknown"
    )


def test_history_still_unknown_after_the_question_ends_as_clarify() -> None:
    ruling = settle(_case(access=(READ,), asked=True), POLICY)

    assert (ruling.result, ruling.open_point) == ("clarify", "history_unknown")


# ---------- C6: one open ticket ----------
def _ticket(level: Any = "read", ticket_type: Any = "access_request", ticket_id: str = "T-1") -> TicketRow:
    return TicketRow(
        ticket_id=ticket_id, ticket_type=ticket_type, access_level=level, queue="Ticket queue", state="open"
    )


# Choices Julian confirms: a ticket at another level, or of the other type, still gets the comment.
@pytest.mark.parametrize(
    ("ticket", "known"),
    [
        (_ticket(), {}),
        (_ticket("read"), {"needed": "edit"}),
        (_ticket("edit"), {"needed": "read"}),
        (_ticket(), {"access": (READ,), "history": "worked_before"}),
        (_ticket(ticket_type="incident"), {}),
        (_ticket(), {"needed": "unknown", "access": (READ,), "history": "never_tried"}),
        (_ticket(), {"needed": "unknown"}),
        (_ticket(), {"owner": None}),
    ],
    ids=[
        "for the level needed",
        "for read when edit is needed",
        "for edit when read is needed",
        "an access request when held access broke",
        "an incident when the access is not held",
        "when the level is not known and some access is held",
        "when the level is unknown",
        "when the resource has no owner",
    ],
)
def test_open_ticket_gets_the_comment_and_keeps_its_own_fields(
    ticket: TicketRow, known: dict[str, Any]
) -> None:
    assert settle(_case(tickets=(ticket,), **known), POLICY) == Ruling(
        "update_ticket",
        _facts(ticket.access_level, ticket.ticket_type, "Ticket queue", "T-1"),
        cites=(RESOURCE, "T-1"),
    )


# C6 replaces a ticket that would otherwise be raised, and under C5 none would be (D-49).
@pytest.mark.parametrize("history", ["never_tried", "never_had"])
@pytest.mark.parametrize(
    "tickets",
    [
        (_ticket(),),
        (_ticket(ticket_type="incident"),),
        (_ticket(ticket_id="T-1"), _ticket(ticket_id="T-2")),
    ],
    ids=["one", "of_the_other_type", "several"],
)
def test_open_ticket_for_access_held_and_never_used_is_left_alone(
    tickets: tuple[TicketRow, ...], history: str
) -> None:
    ruling = settle(_case(access=(READ,), history=history, tickets=tickets), POLICY)

    assert (ruling.result, ruling.facts) == ("nothing_to_do", _facts("read"))


# ---------- C6: several open tickets, where the policy is silent ----------
def test_several_open_tickets_with_one_at_the_level_needed_update_that_one() -> None:
    tickets = (_ticket("read", ticket_id="T-1"), _ticket("edit", ticket_id="T-2"))

    assert settle(_case(needed="edit", tickets=tickets), POLICY).facts.existing_ticket == "T-2"


@pytest.mark.parametrize(("asked", "result"), [(False, "ask"), (True, "clarify")], ids=["first", "asked"])
@pytest.mark.parametrize("needed", ["edit", "read", "unknown"])
def test_several_open_tickets_with_no_single_match_ask_which_one_is_meant(
    needed: str, asked: bool, result: Any
) -> None:
    tickets = (_ticket("read", ticket_id="T-1"), _ticket("read", ticket_id="T-2"))

    assert settle(_case(needed=needed, tickets=tickets, asked=asked), POLICY) == Ruling(
        result,
        _facts(None if needed == "unknown" else needed),
        cites=(RESOURCE, "T-1", "T-2"),
        open_point="which_record",
    )


# ---------- a level or an owner that is not known ----------
@pytest.mark.parametrize(
    ("access", "history"),
    [
        *[((), history) for history in get_args(c.History)],
        *[((held,), history) for held in (READ, EDIT) for history in ("never_had", "never_tried", "unknown")],
        ((READ, EDIT), "worked_before"),
    ],
)
def test_unknown_level_ends_as_clarify_and_is_never_guessed(
    access: tuple[AccessRow, ...], history: str
) -> None:
    assert settle(_case(needed="unknown", access=access, history=history), POLICY) == Ruling(
        "clarify", _facts(None), cites=(RESOURCE,), open_point="level"
    )


# The access that broke is the access held, so its level is on record (D-63).
@pytest.mark.parametrize("held", [READ, EDIT], ids=["read", "edit"])
def test_unknown_level_of_access_that_broke_is_the_one_level_held(held: AccessRow) -> None:
    twice = AccessRow(level=held.level, source_id="GROUP-2")
    ruling = settle(_case(needed="unknown", access=(held, twice), history="worked_before"), POLICY)

    assert ruling == Ruling(
        "incident", _facts(held.level, "incident", "Desk"), cites=(RESOURCE, held.source_id, "GROUP-2")
    )


def test_no_owner_on_the_date_ends_as_clarify_and_names_no_queue() -> None:
    assert settle(_case(owner=None), POLICY) == Ruling(
        "clarify", _facts("read"), cites=(RESOURCE,), open_point="owner"
    )


# ---------- the draft ----------
@pytest.mark.parametrize(
    ("known", "ticket_type", "queue", "existing"),
    [
        ({}, "access_request", "Owner queue", ""),
        ({"access": (READ,), "history": "worked_before"}, "incident", "Desk", ""),
        ({"tickets": (_ticket(),)}, "access_request", "Ticket queue", "T-1"),
    ],
    ids=["access request", "incident", "comment"],
)
def test_draft_of_a_write_is_its_facts_for_the_employee(
    known: dict[str, Any], ticket_type: Any, queue: str, existing: str
) -> None:
    assert draft(settle(_case(**known), POLICY), "E-A") == c.ITDraft(
        employee_id="E-A",
        ticket_type=ticket_type,
        resource_id=RESOURCE,
        access_level="read",
        queue=queue,
        existing_ticket=existing,
    )


@pytest.mark.parametrize(
    "known",
    [{"access": (READ,), "history": "never_tried"}, {"access": (READ,)}, {"owner": None}],
    ids=["nothing to do", "ask", "clarify"],
)
def test_draft_of_a_result_that_writes_nothing_is_none(known: dict[str, Any]) -> None:
    assert draft(settle(_case(**known), POLICY), "E-A") is None
