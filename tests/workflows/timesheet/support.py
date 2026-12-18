"""A stand-in for the Timesheet agent, for tests only.

It does by hand what the agent will do around the rules: it asks the real queries on a real store, stores
what `session` returns, and links the calendar entries. Every model choice is an argument, made by the test.
"""

from datetime import date, time
from typing import Any

from pydantic import JsonValue

from core import contracts as c
from core.ports.graph_store import (
    ChargeCode,
    Edge,
    Node,
    OpenEntries,
    TaskGraph,
    TravelDayCode,
    WeekTimesheet,
    WeekTotals,
)
from workflows.timesheet.rules import InternalCodes, OpenEvent, Session, Stated, Week, answered, session

TASK, EMPLOYEE = "TASK-1", "EMPLOYEE-1"
Props = dict[str, JsonValue]


class StandIn:
    def __init__(self, graph: TaskGraph, internal: InternalCodes, monday: date) -> None:
        self._graph = graph
        self._internal = internal
        self._monday = monday
        self._asked: set[str] = set()
        self.unallocated: list[c.Finding] = []
        self.decisions: list[c.Decision] = []

    def states(self, claim_id: str, claim: c.WorkClaim, project_id: str | None = None) -> None:
        """`project_id` is the M6 choice for the claim's mention."""
        codes = self._graph.query(ChargeCode(project_id=project_id, day=claim.day)) if project_id else ()
        trips = self._graph.query(TravelDayCode(day=claim.day)) if claim.category == "travel" else ()
        stated = Stated(claim_id=claim_id, claim=claim, codes=codes, trips=trips)
        made = session(stated, self._internal, self._monday)
        if isinstance(made, Session):
            props: Props = {"day": made.day.isoformat(), "code": made.code, "minutes": made.minutes}
            node = Node(id=_session_id(claim_id), type="Session", props=props | {"category": made.category})
            self._graph.put_node(node)
            self.decisions.append(made.decision)
        elif made is not None:
            self.unallocated.append(made)

    def corroborates(self, event_id: str, claim_id: str) -> None:
        """The M6 choice that a calendar entry and a claim describe one session."""
        self._graph.put_edge(Edge(src=event_id, type="CORROBORATES", dst=_session_id(claim_id)))

    def cancels(self, message_id: str, event_id: str) -> None:
        """The M3 reading that the organizer's message cancels the entry."""
        self._graph.put_edge(Edge(src=message_id, type="CANCELS", dst=event_id))

    def holds(self, event_id: str) -> None:
        """The M7 reading that a title is a hold or a placeholder."""
        node = self._graph.node(event_id)
        self._graph.put_node(
            Node(id=node.id, type=node.type, props=node.props | {"is_hold": True}, raw=node.raw)
        )

    def answered(self, fact: c.AnswerFact, project_id: str | None = None) -> None:
        """One fact the M4 reading found in the answer about a calendar entry. Work stated in an answer is
        a claim on the day of the entry it is about."""
        event_id, answer_id = fact.about.id, fact.span.source_id
        self._asked.add(event_id)
        made = answered(fact)
        assert made is not None, "the stand-in takes only answers about a calendar entry"
        self.decisions += [made.decision] if made.decision else []
        self._graph.put_edge(
            Edge(src=answer_id, type="SETTLES", dst=event_id, props={"disposition": made.disposition})
        )
        if fact.minutes is not None and fact.category is not None:
            day = date.fromisoformat(str(self._graph.node(event_id).props["day"]))
            claim = c.WorkClaim(day=day, minutes=fact.minutes, category=fact.category, span=fact.span)
            self.states(f"{answer_id}-{event_id}", claim, project_id)

    def week(self) -> Week:
        monday = self._monday
        return Week(
            week_start=monday,
            totals=self._graph.query(WeekTotals()),
            open=tuple(self._open(row.event_id) for row in self._graph.query(OpenEntries(week_start=monday))),
            unallocated=tuple(self.unallocated),
            existing=self._graph.query(WeekTimesheet(week_start=monday)),
        )

    def _open(self, event_id: str) -> OpenEvent:
        props: dict[str, Any] = self._graph.node(event_id).props
        return OpenEvent(
            event_id=event_id,
            day=date.fromisoformat(props["day"]),
            start=time.fromisoformat(props["start"]),
            end=time.fromisoformat(props["end"]),
            is_hold=bool(props.get("is_hold")),
            asked=event_id in self._asked,
        )


def _session_id(claim_id: str) -> str:
    return f"SESSION-{claim_id}"


# ---------- a graph by hand ----------
def code(
    code_id: str, project_id: str, first: date, last: date | None = None, successor: str | None = None
) -> list[Node | Edge]:
    """A charge code as the builder stores it in the reference scope."""
    props: Props = {"valid_from": first.isoformat(), "valid_to": last.isoformat() if last else None}
    items: list[Node | Edge] = [
        Node(id=code_id, type="Code", props=props),
        Edge(src=code_id, type="FUNDS", dst=project_id),
    ]
    if successor:
        items.append(Edge(src=code_id, type="SUCCEEDED_BY", dst=successor))
    return items


def assignment(project_id: str, first: date, last: date | None = None) -> Edge:
    return Edge(src=EMPLOYEE, type="ASSIGNED_TO", dst=project_id, valid_from=first, valid_to=last)


def event(event_id: str, day: date, start: str = "10:00", end: str = "11:00", **changed: Any) -> Node:
    """A calendar entry as the builder stores it: accepted, confirmed, not private."""
    props: Props = {"event_id": event_id, "day": day.isoformat(), "start": start, "end": end}
    flags: Props = {"private": False, "response": "accepted", "status": "confirmed"}
    return Node(id=event_id, type="CalendarEvent", props=props | flags | changed)


def trip(request_id: str, state: str, depart: date, back: date, code_id: str) -> list[Node | Edge]:
    """A travel request of the employee's, as the builder stores it."""
    props: Props = {"state": state, "depart_date": depart.isoformat(), "return_date": back.isoformat()}
    return [
        Node(id=request_id, type="TravelRequest", props=props),
        Edge(src=request_id, type="CHARGED_TO", dst=code_id),
    ]
