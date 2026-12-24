"""The IT access rules: pure functions over the typed records, one policy clause each.

The policy is AQ-IT-ACCESS-2026. Its clauses are cited as C1 to C7, numbered as the policy numbers them.
The graph has already walked the groups (Q3), picked the owner for the date (Q4) and kept only open tickets
(Q5), so nothing here repeats that work.
"""

from dataclasses import dataclass, replace
from typing import Literal

from core.contracts import History, Id, ITDraft, ITFacts, PolicyParams
from core.ports.graph_store import AccessRow, OwnerRow, TicketRow

Result = Literal["update_ticket", "access_request", "incident", "nothing_to_do", "ask", "clarify"]
OpenPoint = Literal["history_unknown", "which_record", "level", "owner"]


@dataclass(frozen=True, slots=True)
class Case:
    """What is known about one employee's request for one resource."""

    resource_id: Id
    needed: Literal["read", "edit", "unknown"]
    history: History
    access: tuple[AccessRow, ...] = ()  # Q3
    tickets: tuple[TicketRow, ...] = ()  # Q5
    owner: OwnerRow | None = None  # Q4, on the date the request was received
    asked: bool = False  # the employee has already had the one question


@dataclass(frozen=True, slots=True)
class Ruling:
    result: Result
    facts: ITFacts
    cites: tuple[Id, ...]  # the records that decided it
    open_point: OpenPoint | None = None  # what is not settled, for `ask` and `clarify`


def settle(case: Case, policy: PolicyParams) -> Ruling:
    """One result for every case (§4.4)."""
    grants = () if case.needed == "unknown" else _grants(case)
    never_used = bool(grants) and case.history in ("never_tried", "never_had")
    # C6, before the access: a second ticket is never raised. C6 stands in for a ticket that would be raised,
    # and C5 raises none, so access held and never used needs no comment either (D-49).
    if case.tickets and not never_used:
        return _on_open_tickets(case)
    if broke := _level_that_broke(case):
        case = replace(case, needed=broke)
        grants = _grants(case)
    if case.needed == "unknown":
        return _clarify(case, "level")
    if not grants:
        return _request(case)
    cites = (case.resource_id, *grants)
    match case.history:
        case "worked_before":  # C4
            return Ruling("incident", _facts(case, "incident", policy.service_desk_queue), cites)
        case "never_tried" | "never_had":  # C5
            return Ruling("nothing_to_do", _facts(case, "none", ""), cites)
        case "unknown":
            return _ask(case, cites, "history_unknown")


def draft(ruling: Ruling, employee_id: Id) -> ITDraft | None:
    """What the employee is asked to confirm. None for a result that writes nothing."""
    facts = ruling.facts
    if facts.ticket_type == "none" or facts.access_level is None:
        return None
    return ITDraft(
        employee_id=employee_id,
        ticket_type=facts.ticket_type,
        resource_id=facts.resource_id,
        access_level=facts.access_level,
        queue=facts.queue,
        existing_ticket=facts.existing_ticket,
    )


def _on_open_tickets(case: Case) -> Ruling:
    """Of several, the only one at the level needed. The policy is silent, so otherwise the employee says."""
    at_level = [ticket for ticket in case.tickets if ticket.access_level == case.needed]
    meant = case.tickets if len(case.tickets) == 1 else at_level
    if len(meant) == 1:
        return _update(case, meant[0])
    return _ask(case, (case.resource_id, *(ticket.ticket_id for ticket in case.tickets)), "which_record")


def _update(case: Case, ticket: TicketRow) -> Ruling:
    """C6. The ticket keeps its own type, level and queue, whatever is needed now: a comment changes none."""
    facts = ITFacts(
        resource_id=case.resource_id,
        access_level=ticket.access_level,
        ticket_type=ticket.ticket_type,
        queue=ticket.queue,
        existing_ticket=ticket.ticket_id,
    )
    return Ruling("update_ticket", facts, cites=(case.resource_id, ticket.ticket_id))


def _grants(case: Case) -> tuple[Id, ...]:
    """C2. The grants and groups that give the level needed. Edit includes read."""
    enough = ("edit",) if case.needed == "edit" else ("read", "edit")
    return tuple(dict.fromkeys(row.source_id for row in case.access if row.level in enough))


def _level_that_broke(case: Case) -> Literal["read", "edit"] | None:
    """C4. Access that stopped working is access held, so one level held is the level to repair (D-63)."""
    if case.needed != "unknown" or case.history != "worked_before":
        return None
    held = {row.level for row in case.access}
    return held.pop() if len(held) == 1 else None


def _request(case: Case) -> Ruling:
    """C3. Access not held is requested from the owner on the date of the request."""
    if case.owner is None:
        return _clarify(case, "owner")
    facts = _facts(case, "access_request", case.owner.queue)
    return Ruling("access_request", facts, cites=(case.resource_id,))


def _clarify(case: Case, point: OpenPoint) -> Ruling:
    return Ruling("clarify", _facts(case, "none", ""), (case.resource_id,), point)


def _ask(case: Case, cites: tuple[Id, ...], point: OpenPoint) -> Ruling:
    """One question. If its answer left the point open, stop without a ticket."""
    return Ruling("clarify" if case.asked else "ask", _facts(case, "none", ""), cites, point)


def _facts(case: Case, ticket_type: Literal["access_request", "incident", "none"], queue: str) -> ITFacts:
    return ITFacts(
        resource_id=case.resource_id,
        access_level=None if case.needed == "unknown" else case.needed,
        ticket_type=ticket_type,
        queue=queue,
        existing_ticket="",
    )
