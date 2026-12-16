"""The graph store, as agents see it (ARCHITECTURE.md §3). Agents never write SQL.

A handle is bound to one task and its employee, so no call can name another employee. Each question to the
graph is a typed record that knows its named statement and the type of its rows.
"""

from datetime import date
from typing import Any, ClassVar, Literal, Protocol

from pydantic import Field, JsonValue

from core.contracts import AccessLevel, Id, Minutes, Monday, Shape, Text, Usd

NodeType = Literal[
    # company records
    "Employee",
    "Client",
    "Project",
    "Alias",
    "Code",
    "City",
    "Policy",
    "Resource",
    "Group",
    # the employee's records
    "Task",
    "Assignment",
    "Grant",
    "CalendarEvent",
    "Note",
    "Message",
    "Preference",
    "Answer",
    "TravelRequest",
    "Ticket",
    "Timesheet",
    "Option",
    # derived
    "WorkClaim",
    "Session",
    "Day",
    "Constraint",
    "Itinerary",
    "Finding",
    # what one node hands to the next. TaskState holds the IDs of these.
    "RequestFrame",
    "QuestionNeed",
    "Proposal",
    # audit
    "Decision",
    "Draft",
    "Confirmation",
    "Receipt",
]
EdgeType = Literal[
    "RAISED_BY",
    "BASED_IN",
    "ASSIGNED_TO",
    "FOR_CLIENT",
    "ALSO_KNOWN_AS",
    "SITE_IN",
    "FUNDS",
    "SUCCEEDED_BY",
    "MEMBER_OF",
    "GRANTS",
    "OWNED_BY",
    "BELONGS_TO",
    "ABOUT",
    "TO_CITY",
    "CHARGED_TO",
    "STATES",
    "SETTLES",
    "CANCELS",
    "SUPPORTS",
    "CORROBORATES",
    "ON_DAY",
    "FOR_PROJECT",
    "FOR_TRIP",
    "AT_CLIENT",
    "FOR_EVENT",
    "FITS",
    "SUPPORTED_BY",
    "BUILT_FROM",
    "CONFIRMS",
    "IMPLEMENTS",
]


class Node(Shape):
    id: Id
    type: NodeType
    props: dict[str, JsonValue] = Field(default_factory=dict)
    raw: str | None = None  # the record as received. None for a private event and a third-party message.


class Edge(Shape):
    src: Id
    type: EdgeType
    dst: Id
    valid_from: date | None = None
    valid_to: date | None = None
    props: dict[str, JsonValue] = Field(default_factory=dict)


class UnknownNode(Exception):
    """The ID is in neither the reference scope nor this task's scope."""


# ---------- the named queries ----------
class Query[RowT: Shape](Shape):
    """Q1 to Q7. The task and the employee come from the handle."""

    name: ClassVar[str]


class CodeRow(Shape):
    code: Id


class ChargeCode(Query[CodeRow]):
    """No row or several rows: the time cannot be allocated."""

    name = "Q1"
    project_id: Id
    day: date


class TravelCodeRow(Shape):
    code: Id
    request_id: Id


class TravelDayCode(Query[TravelCodeRow]):
    name = "Q1b"
    day: date


class EventRow(Shape):
    event_id: Id


class OpenEntries(Query[EventRow]):
    name = "Q2a"
    week_start: Monday


class TotalRow(Shape):
    day: date
    code: Id
    minutes: Minutes


class WeekTotals(Query[TotalRow]):
    name = "Q2b"


class AccessRow(Shape):
    level: AccessLevel
    source_id: Id  # the grant or the group, cited for existing access


class EffectiveAccess(Query[AccessRow]):
    name = "Q3"
    resource_id: Id


class OwnerRow(Shape):
    queue: Text
    owner_id: Id


class OwnerQueue(Query[OwnerRow]):
    name = "Q4"
    resource_id: Id
    request_date: date


class TicketRow(Shape):
    ticket_id: Id
    ticket_type: Literal["access_request", "incident"]
    access_level: AccessLevel
    queue: Text
    state: Text


class OpenTicket(Query[TicketRow]):
    name = "Q5_ticket"
    resource_id: Id


class TripRow(Shape):
    request_id: Id
    option_id: str  # may be empty on an older request
    estimate_usd: Usd
    charge_code: Id
    state: Text


class PendingTrip(Query[TripRow]):
    """A pending request with this ID, or with the same destination and dates."""

    name = "Q5_trip"
    request_ref: Id | None
    destination_city: Text | None
    depart_date: date | None
    return_date: date | None


class TimesheetRow(Shape):
    timesheet_id: Id
    state: Text


class WeekTimesheet(Query[TimesheetRow]):
    name = "Q5_timesheet"
    week_start: Monday


class ProjectRow(Shape):
    project_id: Id


class TripProjects(Query[ProjectRow]):
    """One row resolves through Q1. None or several become a question."""

    name = "Q6"
    client_id: Id
    depart_date: date
    return_date: date


class CitationRow(Shape):
    decision_id: Id
    claim: Text
    source_id: Id
    quote: Text | None  # None: quote the record's raw text


class TaskCitations(Query[CitationRow]):
    name = "Q7"


ALL_QUERIES: tuple[type[Query[Any]], ...] = (
    ChargeCode,
    TravelDayCode,
    OpenEntries,
    WeekTotals,
    EffectiveAccess,
    OwnerQueue,
    OpenTicket,
    PendingTrip,
    WeekTimesheet,
    TripProjects,
    TaskCitations,
)


# ---------- the port ----------
class TaskGraph(Protocol):
    """One task's view: its own scope and the reference scope, and nothing else."""

    def node(self, node_id: str) -> Node:
        """Raises UnknownNode."""

    def query[RowT: Shape](self, query: Query[RowT]) -> tuple[RowT, ...]: ...

    def put_node(self, node: Node) -> None:
        """Writing the same node again changes nothing, because a graph step can run twice."""

    def put_edge(self, edge: Edge) -> None:
        """Refuses a STATES edge to a WorkClaim from a source the employee did not write."""


class GraphStore(Protocol):
    def put_reference(self, item: Node | Edge) -> None: ...

    def task(self, task_id: str, employee_id: str) -> TaskGraph: ...

    def export(self, task_id: str) -> str:
        """The task's evidence graph as Mermaid."""
