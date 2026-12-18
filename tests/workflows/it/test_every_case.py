"""Every combination of what can be known about a request, not a sample of them (§4.4)."""

import itertools
from datetime import time
from typing import Any, get_args

import pytest

from core import contracts as c
from core.ports.graph_store import AccessRow, OwnerRow, TicketRow
from workflows.it.rules import Case, draft, settle

POLICY = c.PolicyParams(
    limit_usd_by_tier=(),
    same_day_departure_from=time(12),
    same_day_return_until=time(16),
    arrival_buffer_minutes=0,
    departure_buffer_minutes=0,
    service_desk_queue="Desk",
)


def _ticket(ticket_id: str, level: Any, ticket_type: Any) -> TicketRow:
    return TicketRow(
        ticket_id=ticket_id, ticket_type=ticket_type, access_level=level, queue="Ticket queue", state="open"
    )


ONE = [_ticket("T-1", *kind) for kind in itertools.product(["read", "edit"], ["access_request", "incident"])]
TWO = [_ticket("T-2", *kind) for kind in itertools.product(["read", "edit"], ["access_request", "incident"])]
TICKETS = [(), *((ticket,) for ticket in ONE), *itertools.product(ONE, TWO)]
HELD = {
    "none": (),
    "read": (AccessRow(level="read", source_id="GROUP-R"),),
    "edit": (AccessRow(level="edit", source_id="GRANT-E"),),
}
CASES = [
    (
        held,
        Case(
            resource_id="RES-A",
            needed=needed,
            history=history,
            access=HELD[held],
            tickets=tickets,
            owner=owner,
            asked=asked,
        ),
    )
    for tickets, held, needed, history, owner, asked in itertools.product(
        TICKETS,
        HELD,
        ("read", "edit", "unknown"),
        get_args(c.History),
        (OwnerRow(queue="Owner queue", owner_id="E-OWNER"), None),
        (False, True),
    )
]
COVERS = {("read", "read"), ("edit", "read"), ("edit", "edit")}  # (held, needed), written out from C2


def _results(*, ticket: bool | None = None, held: bool | None = None, history: str | None = None) -> set[str]:
    """The results of every case that fits. A level that is not known is neither held nor not held."""
    return {
        settle(case, POLICY).result
        for level, case in CASES
        if ticket in (None, bool(case.tickets))
        and (held is None or (case.needed != "unknown" and held == ((level, case.needed) in COVERS)))
        and history in (None, case.history)
    }


def test_the_cases_are_every_combination() -> None:
    assert len(CASES) == 21 * 3 * 3 * 4 * 2 * 2


def test_open_ticket_never_leads_to_a_new_ticket() -> None:
    assert _results(ticket=True) == {"update_ticket", "nothing_to_do", "ask", "clarify"}


@pytest.mark.parametrize("history", ["never_tried", "never_had"])
def test_access_held_and_never_used_needs_nothing_with_or_without_an_open_ticket(history: str) -> None:
    assert _results(held=True, history=history) == {"nothing_to_do"}


@pytest.mark.parametrize("history", ["worked_before", "unknown"])
def test_open_ticket_for_access_that_may_have_broken_is_never_left_alone(history: str) -> None:
    assert _results(ticket=True, history=history) == {"update_ticket", "ask", "clarify"}


def test_access_held_never_leads_to_an_access_request() -> None:
    assert _results(ticket=False, held=True) == {"incident", "nothing_to_do", "ask", "clarify"}


def test_access_not_held_never_leads_to_an_incident_or_to_nothing_to_do() -> None:
    assert _results(ticket=False, held=False) == {"access_request", "clarify"}


def test_unknown_history_on_held_access_never_creates_a_ticket() -> None:
    assert _results(ticket=False, held=True, history="unknown") == {"ask", "clarify"}


def test_no_question_is_asked_twice() -> None:
    assert "ask" not in {settle(case, POLICY).result for _, case in CASES if case.asked}


def test_a_write_and_only_a_write_has_a_draft_and_nothing_left_open() -> None:
    writes = {"update_ticket", "access_request", "incident"}
    wrong = [
        case
        for _, case in CASES
        for ruling in [settle(case, POLICY)]
        if (ruling.result in writes) != (draft(ruling, "E-A") is not None)
        or (ruling.result in {"ask", "clarify"}) != (ruling.open_point is not None)
    ]

    assert wrong == []


def test_a_queue_is_named_only_by_the_ticket_the_owner_or_the_policy() -> None:
    queues = {(ruling.result, ruling.facts.queue) for _, case in CASES for ruling in [settle(case, POLICY)]}

    assert queues == {
        ("update_ticket", "Ticket queue"),
        ("access_request", "Owner queue"),
        ("incident", "Desk"),
        ("nothing_to_do", ""),
        ("ask", ""),
        ("clarify", ""),
    }
