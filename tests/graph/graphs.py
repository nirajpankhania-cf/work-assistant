"""One hand-built graph with the shapes of the development records and the cases they lack.

The rows are plain tuples, so the store and the plain-Python oracle load exactly the same graph.
Task A is the task under test. Task B is another task of the same employee.
"""

from datetime import date
from typing import Any

from core.graph.sqlite_store import SqliteGraphStore
from core.ports import graph_store as port
from tests.graph.oracle import Edge, Graph, Node

A, B = "WA-D003", "WA-D008"
EMPLOYEE = "E-1042"
WEEK = {"monday": "2026-07-13", "friday": "2026-07-17"}


def _event(scope: str, event_id: str, **changed: object) -> Node:
    props: dict[str, object] = {
        "day": "2026-07-14",
        "private": 0,
        "response": "accepted",
        "status": "confirmed",
        "is_hold": 0,
    }
    return (scope, event_id, "CalendarEvent", props | changed)


def _session(scope: str, session_id: str, code: str | None, minutes: int, category: str) -> Node:
    return (
        scope,
        session_id,
        "Session",
        {"day": "2026-07-14", "code": code, "minutes": minutes, "category": category},
    )


def _ticket(scope: str, ticket_id: str, state: str, ticket_type: str, level: str, queue: str) -> Node:
    props: dict[str, object] = {
        "state": state,
        "ticket_type": ticket_type,
        "access_level": level,
        "queue": queue,
    }
    return (scope, ticket_id, "Ticket", props)


def _trip(scope: str, request_id: str, state: str, city: str, depart: str, back: str) -> Node:
    props: dict[str, object] = {
        "state": state,
        "destination_city": city,
        "depart_date": depart,
        "return_date": back,
        "option_id": f"OPT-{request_id}",
        "estimate_usd": 535,
        "charge_code": "MEA-DEL-01",
    }
    return (scope, request_id, "TravelRequest", props)


TRAVEL_CLAIM = "Travel time on 14 July is charged to the trip's code."
POLICY_QUOTE = "Travel time is charged to the code of the approved trip."

REF_NODES: list[Node] = [
    # MEA-DEL-01 closes on Wednesday 15 July and names MEA-DEL-02 as its successor.
    ("ref", "MEA-DEL-01", "Code", {"valid_from": "2026-01-01", "valid_to": "2026-07-15"}),
    ("ref", "MEA-DEL-02", "Code", {"valid_from": "2026-07-16", "valid_to": None}),
    ("ref", "LAR-CLA-01", "Code", {"valid_from": "2026-01-01", "valid_to": None}),
    ("ref", "AQ-TIME-2026", "Policy", {}),
    ("ref", "CITY-DFW", "City", {}),  # task A holds a node with this ID too
]
REF_EDGES: list[Edge] = [
    ("ref", "MEA-DEL-01", "FUNDS", "PRJ-D01", None, None, {}),
    ("ref", "MEA-DEL-01", "SUCCEEDED_BY", "MEA-DEL-02", None, None, {}),
    ("ref", "MEA-DEL-02", "SUCCEEDED_BY", "MEA-DEL-01", None, None, {}),  # a cycle must terminate
    ("ref", "LAR-CLA-01", "FUNDS", "PRJ-D02", None, None, {}),
    # Groups nested three deep, with a cycle. Only the deepest grants anything.
    ("ref", "GRP-D01", "MEMBER_OF", "GRP-D02", None, None, {}),
    ("ref", "GRP-D02", "MEMBER_OF", "GRP-D03", None, None, {}),
    ("ref", "GRP-D03", "MEMBER_OF", "GRP-D01", None, None, {}),
    ("ref", "GRP-D03", "GRANTS", "RES-D01", None, None, {"level": "read"}),
    ("ref", "GRP-D09", "GRANTS", "RES-D03", None, None, {"level": "edit"}),  # a group A is not in
    # RES-D01 changes owner on 18 July.
    ("ref", "RES-D01", "OWNED_BY", "E-D902", "2025-06-01", None, {"queue": "Project Workspace Access"}),
    ("ref", "RES-D01", "OWNED_BY", "E-D903", "2026-07-18", None, {"queue": "Analytics Access"}),
    # CL-D01 has two projects. The employee is on neither of the others' projects for the whole of July.
    ("ref", "PRJ-D01", "FOR_CLIENT", "CL-D01", None, None, {}),
    ("ref", "PRJ-D11", "FOR_CLIENT", "CL-D01", None, None, {}),
    ("ref", "PRJ-D02", "FOR_CLIENT", "CL-D02", None, None, {}),
    ("ref", "PRJ-D05", "FOR_CLIENT", "CL-D05", None, None, {}),
]
A_NODES: list[Node] = [
    _event(A, "EV-COVERED"),
    _event(A, "EV-UNCOVERED"),
    _event(A, "EV-UNCOVERED-2", day="2026-07-15"),
    _event(A, "EV-HOLD", is_hold=1),
    _event(A, "EV-PRIVATE", private=1),
    _event(A, "EV-DECLINED", response="declined"),
    _event(A, "EV-CANCELED", status="canceled"),
    _event(A, "EV-CANCELED-BY-MESSAGE"),
    _event(A, "EV-ANSWERED", is_hold=1),
    _event(A, "EV-UNDECIDED", is_hold=1),
    _event(A, "EV-FRIDAY", day="2026-07-17"),  # the last day the week covers
    _event(A, "EV-SATURDAY", day="2026-07-18"),
    _event(A, "EV-NEXT-WEEK", day="2026-07-21"),
    # A note and an invite for one session are one Session node, so it is summed once.
    _session(A, "SES-1", "MEA-DEL-01", 150, "project"),
    _session(A, "SES-2", "MEA-DEL-01", 90, "project"),
    _session(A, "SES-3", "INT-ADM", 60, "admin"),
    _session(A, "SES-4", None, 45, "not_work"),
    _ticket(A, "IT-1901", "pending_owner_approval", "access_request", "edit", "Source Control Access"),
    _ticket(A, "IT-1902", "closed", "access_request", "read", "Analytics Access"),
    _ticket(A, "IT-1903", "open_service_desk", "incident", "read", "Service Desk - Access Issues"),
    _trip(A, "TR-0315", "pending_manager", "Dallas", "2026-07-28", "2026-07-29"),
    _trip(A, "TR-0316", "pending_exception_approval", "Atlanta", "2026-08-03", "2026-08-04"),
    _trip(A, "TR-0302", "approved", "Houston", "2026-07-13", "2026-07-14"),
    (A, "TS-0058", "Timesheet", {"week_start": "2026-07-13", "state": "submitted_pending_manager"}),
    _trip(A, "TR-0320", "approved", "Dallas", "2026-07-20", "2026-07-22"),
    _trip(A, "TR-0321", "approved", "Atlanta", "2026-07-14", "2026-07-15"),  # overlaps TR-0302 on 14 July
    _trip(A, "TR-0322", "approved", "Denver", "2026-07-24", "2026-07-24"),  # no CHARGED_TO edge
    (A, "DEC-1", "Decision", {"claim": TRAVEL_CLAIM}),
    (A, "DEC-2", "Decision", {"claim": "A decision that rests on no source."}),
    (A, "NT-D001", "Note", {}),
    (A, "CITY-DFW", "City", {}),
]
A_EDGES: list[Edge] = [
    (A, EMPLOYEE, "ASSIGNED_TO", "PRJ-D01", "2026-02-01", None, {"assignment_id": "AS-D001"}),
    (
        A,
        EMPLOYEE,
        "ASSIGNED_TO",
        "PRJ-D02",
        "2026-02-01",
        "2026-07-14",
        {"assignment_id": "AS-D002"},
    ),  # ended
    (A, EMPLOYEE, "MEMBER_OF", "GRP-D01", None, None, {}),
    (A, EMPLOYEE, "GRANTS", "RES-D02", None, None, {"level": "edit", "grant_id": "GR-D001"}),
    (A, "EV-COVERED", "CORROBORATES", "SES-1", None, None, {}),
    (A, "EV-HOLD", "CORROBORATES", "SES-1", None, None, {}),
    (A, "MSG-D0001", "CANCELS", "EV-CANCELED-BY-MESSAGE", None, None, {}),
    (A, "ANS-D0001", "SETTLES", "EV-ANSWERED", None, None, {"disposition": "work"}),
    (A, "ANS-D0002", "SETTLES", "EV-UNDECIDED", None, None, {"disposition": "undecided"}),
    (A, "IT-1901", "ABOUT", "RES-D03", None, None, {}),
    (A, "IT-1902", "ABOUT", "RES-D02", None, None, {}),
    (A, "IT-1903", "ABOUT", "RES-D04", None, None, {}),
    (A, "TR-0302", "CHARGED_TO", "MEA-DEL-01", None, None, {}),
    (A, "TR-0315", "CHARGED_TO", "MEA-DEL-01", None, None, {}),  # pending
    (A, "TR-0320", "CHARGED_TO", "LAR-CLA-01", None, None, {}),
    (A, "TR-0321", "CHARGED_TO", "LAR-CLA-01", None, None, {}),
    (A, EMPLOYEE, "ASSIGNED_TO", "PRJ-D01", "2026-06-01", None, {"assignment_id": "AS-D003"}),  # a second row
    (A, EMPLOYEE, "ASSIGNED_TO", "PRJ-D11", "2026-07-01", "2026-07-28", {"assignment_id": "AS-D004"}),
    (A, "DEC-1", "SUPPORTED_BY", "AQ-TIME-2026", None, None, {"quote": POLICY_QUOTE}),
    (A, "DEC-1", "SUPPORTED_BY", "NT-D001", None, None, {}),
    (A, "DEC-1", "SUPPORTED_BY", "CITY-DFW", None, None, {}),
    (A, "DEC-1", "SUPPORTED_BY", "NT-B-ONLY", None, None, {}),  # a source this task cannot reach
]
# Task B: every row is built to change one of A's answers if one read of one query leaks.
B_NODES: list[Node] = [
    (
        "WA-D008",
        "MEA-DEL-01",
        "Code",
        {"valid_from": "2026-01-01", "valid_to": None},
    ),  # Q1: reopens the closed code
    _event(B, "EV-B"),  # Q2a: one more entry to ask about
    _session(B, "SES-B", "MEA-DEL-01", 777, "project"),  # Q2b: inflates the week
    _ticket(B, "IT-B", "pending_owner_approval", "access_request", "read", "Analytics Access"),  # Q5_ticket
    _trip(B, "TR-B", "pending_manager", "Houston", "2026-07-13", "2026-07-14"),  # Q5_trip: the approved trip
    _trip(B, "TR-0302", "pending_manager", "Houston", "2026-07-13", "2026-07-14"),  # Q5_trip: A's approved ID
    (B, "TS-B", "Timesheet", {"week_start": "2026-07-20", "state": "approved"}),  # Q5_timesheet
    _trip(B, "TR-0315", "approved", "Dallas", "2026-07-28", "2026-07-29"),  # Q1b: A's pending ID, approved
    _trip(B, "TR-B-APPROVED", "approved", "Denver", "2026-07-23", "2026-07-23"),  # Q1b: a day A has no trip
    (B, "DEC-B", "Decision", {"claim": "A decision of task B."}),  # Q7: one more decision
    (B, "NT-B-ONLY", "Note", {}),  # Q7: the source A's decision names and cannot reach
]
B_EDGES: list[Edge] = [
    (B, "LAR-CLA-01", "FUNDS", "PRJ-D01", None, None, {}),  # Q1: a second code for the project
    (B, "MEA-DEL-02", "SUCCEEDED_BY", "LAR-CLA-01", None, None, {}),  # Q1: a false successor
    (B, EMPLOYEE, "ASSIGNED_TO", "PRJ-D02", "2026-02-01", None, {}),  # Q1: the ended assignment, still open
    (B, "MSG-B", "CANCELS", "EV-UNCOVERED", None, None, {}),  # Q2a
    (B, "EV-UNCOVERED-2", "CORROBORATES", "SES-B", None, None, {}),  # Q2a
    (B, "ANS-B", "SETTLES", "EV-UNDECIDED", None, None, {"disposition": "work"}),  # Q2a
    (B, EMPLOYEE, "MEMBER_OF", "GRP-D09", None, None, {}),  # Q3: a group A's task did not read
    (B, "GRP-D03", "MEMBER_OF", "GRP-D09", None, None, {}),  # Q3: false nesting
    (B, EMPLOYEE, "GRANTS", "RES-D05", None, None, {"level": "edit", "grant_id": "GR-B"}),  # Q3: direct grant
    (B, "GRP-D01", "GRANTS", "RES-D05", None, None, {"level": "edit"}),  # Q3: group grant
    (B, "RES-D01", "OWNED_BY", "E-D904", "2026-07-01", None, {"queue": "Source Control Access"}),  # Q4
    (B, "IT-B", "ABOUT", "RES-D02", None, None, {}),  # Q5_ticket: an open ticket where A's is closed
    (B, "IT-1901", "ABOUT", "RES-D05", None, None, {}),  # Q5_ticket: A's open ticket, pointed elsewhere
    (B, "TR-B-APPROVED", "CHARGED_TO", "MEA-DEL-02", None, None, {}),  # Q1b
    (B, "TR-0320", "CHARGED_TO", "MEA-DEL-02", None, None, {}),  # Q1b: a second code for A's trip
    (B, "TR-0322", "CHARGED_TO", "MEA-DEL-02", None, None, {}),  # Q1b: a code for A's trip that has none
    (B, "PRJ-D02", "FOR_CLIENT", "CL-D01", None, None, {}),  # Q6: another client's project, moved
    (B, EMPLOYEE, "ASSIGNED_TO", "PRJ-D05", "2026-02-01", None, {}),  # Q6: a project A is not on
    (B, "DEC-B", "SUPPORTED_BY", "AQ-TIME-2026", None, None, {}),  # Q7
    (B, "DEC-2", "SUPPORTED_BY", "AQ-TIME-2026", None, None, {}),  # Q7: a source for A's decision with none
]

GRAPH_A = Graph(REF_NODES + A_NODES, REF_EDGES + A_EDGES)
GRAPH_A_AND_B = Graph(GRAPH_A.nodes + B_NODES, GRAPH_A.edges + B_EDGES)

Params = dict[str, Any]
Rows = list[dict[str, Any]]
Case = tuple[port.Query[Any], str, Params, Rows]
WEEK_START = date(2026, 7, 13)
# The columns of each oracle row, in the order the oracle returns them.
ORACLE_COLUMNS = {
    "Q1": ("code",),
    "Q2a": ("event_id",),
    "Q2b": ("day", "code", "minutes"),
    "Q3": ("level", "source_id"),
    "Q4": ("queue", "owner_id"),
    "Q5_ticket": ("ticket_id", "state", "ticket_type", "access_level", "queue"),
    "Q5_trip": ("request_id", "option_id", "estimate_usd", "charge_code", "state"),
    "Q5_timesheet": ("timesheet_id", "state"),
    "Q1b": ("code", "request_id"),
    "Q6": ("project_id",),
    "Q7": ("decision_id", "claim", "source_id", "quote"),
}


def _code(project: str, day: str, *codes: str) -> Case:
    question = port.ChargeCode(project_id=project, day=date.fromisoformat(day))
    return (
        question,
        "Q1",
        {"employee": EMPLOYEE, "project": project, "day": day},
        [{"code": c} for c in codes],
    )


def _travel(day: str, *charged: tuple[str, str]) -> Case:
    rows = [{"code": code, "request_id": request} for code, request in charged]
    return port.TravelDayCode(day=date.fromisoformat(day)), "Q1b", {"day": day}, rows


def _projects(client: str, depart: str, back: str, *projects: str) -> Case:
    question = port.TripProjects(
        client_id=client, depart_date=date.fromisoformat(depart), return_date=date.fromisoformat(back)
    )
    params = {"employee": EMPLOYEE, "client_id": client, "depart_date": depart, "return_date": back}
    return question, "Q6", params, [{"project_id": project} for project in projects]


def _access(resource: str, *held: tuple[str, str]) -> Case:
    rows = [{"level": level, "source_id": source} for level, source in held]
    return (
        port.EffectiveAccess(resource_id=resource),
        "Q3",
        {"employee": EMPLOYEE, "resource": resource},
        rows,
    )


def _owner(day: str, *owners: tuple[str, str]) -> Case:
    question = port.OwnerQueue(resource_id="RES-D01", request_date=date.fromisoformat(day))
    rows = [{"queue": queue, "owner_id": owner} for queue, owner in owners]
    return question, "Q4", {"resource": "RES-D01", "request_date": day}, rows


def _open(resource: str, *tickets: dict[str, Any]) -> Case:
    return port.OpenTicket(resource_id=resource), "Q5_ticket", {"resource": resource}, list(tickets)


def _pending(
    request_ref: str | None, city: str | None, depart: str | None, back: str | None, *found: tuple[str, str]
) -> Case:
    question = port.PendingTrip(
        request_ref=request_ref,
        destination_city=city,
        depart_date=date.fromisoformat(depart) if depart else None,
        return_date=date.fromisoformat(back) if back else None,
    )
    params = {
        "request_ref": request_ref,
        "destination_city": city,
        "depart_date": depart,
        "return_date": back,
    }
    rows = [
        {
            "request_id": i,
            "option_id": f"OPT-{i}",
            "estimate_usd": 535,
            "charge_code": "MEA-DEL-01",
            "state": state,
        }
        for i, state in found
    ]
    return question, "Q5_trip", params, rows


def _sheet(monday: str, *sheets: tuple[str, str]) -> Case:
    rows = [{"timesheet_id": i, "state": state} for i, state in sheets]
    return port.WeekTimesheet(week_start=date.fromisoformat(monday)), "Q5_timesheet", {"monday": monday}, rows


OPEN_1901 = {
    "ticket_id": "IT-1901",
    "ticket_type": "access_request",
    "access_level": "edit",
    "queue": "Source Control Access",
    "state": "pending_owner_approval",
}
OPEN_1903 = {
    "ticket_id": "IT-1903",
    "ticket_type": "incident",
    "access_level": "read",
    "queue": "Service Desk - Access Issues",
    "state": "open_service_desk",
}
ASK_ABOUT = ["EV-FRIDAY", "EV-HOLD", "EV-UNCOVERED", "EV-UNCOVERED-2", "EV-UNDECIDED"]
TOTALS: Rows = [
    {"day": "2026-07-14", "code": "INT-ADM", "minutes": 60},
    {"day": "2026-07-14", "code": "MEA-DEL-01", "minutes": 240},
]
# What the case shows: (the typed question, its statement, the statement's parameters, task A's rows).
# The statement and its parameters are what a plain connection and the oracle are given.
CASES: dict[str, Case] = {
    "Q1 code before it closes": _code("PRJ-D01", "2026-07-15", "MEA-DEL-01"),
    "Q1 successor after the close": _code("PRJ-D01", "2026-07-16", "MEA-DEL-02"),
    "Q1 no code once the assignment ended": _code("PRJ-D02", "2026-07-15"),
    "Q1 code while the assignment ran": _code("PRJ-D02", "2026-07-14", "LAR-CLA-01"),
    "Q1 no code for a project with no assignment": _code("PRJ-D03", "2026-07-14"),
    "Q2a entries to ask about": (
        port.OpenEntries(week_start=WEEK_START),
        "Q2a",
        dict(WEEK),
        [{"event_id": event} for event in ASK_ABOUT],
    ),
    "Q2b each session once": (port.WeekTotals(), "Q2b", {}, TOTALS),
    "Q3 read through three nested groups with a cycle": _access("RES-D01", ("read", "GRP-D03")),
    "Q3 direct grant": _access("RES-D02", ("edit", "GR-D001")),
    "Q3 no access through a group the employee is not in": _access("RES-D03"),
    "Q3 no access at all": _access("RES-D05"),
    "Q4 owner before the transfer": _owner("2026-07-17", ("Project Workspace Access", "E-D902")),
    "Q4 owner on the transfer date": _owner("2026-07-18", ("Analytics Access", "E-D903")),
    "Q4 no owner before the first one": _owner("2025-05-31"),
    "Q5_ticket open ticket for the resource": _open("RES-D03", OPEN_1901),
    "Q5_ticket open service desk incident": _open("RES-D04", OPEN_1903),
    "Q5_ticket closed ticket": _open("RES-D02"),
    "Q5_ticket ticket for another resource": _open("RES-D05"),
    "Q5_trip named pending request": _pending("TR-0315", None, None, None, ("TR-0315", "pending_manager")),
    "Q5_trip same destination and dates, not named": _pending(
        None, "Dallas", "2026-07-28", "2026-07-29", ("TR-0315", "pending_manager")
    ),
    "Q5_trip pending exception approval": _pending(
        None, "Atlanta", "2026-08-03", "2026-08-04", ("TR-0316", "pending_exception_approval")
    ),
    "Q5_trip same destination, other dates": _pending(None, "Dallas", "2026-07-28", "2026-07-30"),
    "Q5_trip same dates, other destination": _pending(None, "Denver", "2026-08-03", "2026-08-04"),
    "Q5_trip named request that is approved": _pending("TR-0302", None, None, None),
    "Q5_trip approved request for the same trip": _pending(None, "Houston", "2026-07-13", "2026-07-14"),
    "Q5_trip named one and a same-trip one": _pending(
        "TR-0316",
        "Dallas",
        "2026-07-28",
        "2026-07-29",
        ("TR-0315", "pending_manager"),
        ("TR-0316", "pending_exception_approval"),
    ),
    "Q5_timesheet timesheet for the week": _sheet("2026-07-13", ("TS-0058", "submitted_pending_manager")),
    "Q5_timesheet no timesheet for another week": _sheet("2026-07-20"),
    "Q1b day inside an approved trip": _travel("2026-07-21", ("LAR-CLA-01", "TR-0320")),
    "Q1b first day of an approved trip": _travel("2026-07-20", ("LAR-CLA-01", "TR-0320")),
    "Q1b last day of an approved trip": _travel("2026-07-22", ("LAR-CLA-01", "TR-0320")),
    "Q1b day before the trip": _travel("2026-07-19"),
    "Q1b day after the trip": _travel("2026-07-23"),
    "Q1b pending request that covers the day": _travel("2026-07-28"),
    "Q1b two approved requests that overlap on the day": _travel(
        "2026-07-14", ("MEA-DEL-01", "TR-0302"), ("LAR-CLA-01", "TR-0321")
    ),
    "Q1b approved request with no charged code": _travel("2026-07-24"),
    "Q6 one project of the client": _projects("CL-D01", "2026-08-03", "2026-08-04", "PRJ-D01"),
    "Q6 two projects of the client, each once": _projects(
        "CL-D01", "2026-07-20", "2026-07-21", "PRJ-D01", "PRJ-D11"
    ),
    "Q6 no project the employee is on": _projects("CL-D05", "2026-07-20", "2026-07-21"),
    "Q6 assignment that ends mid-trip": _projects("CL-D01", "2026-07-28", "2026-07-29", "PRJ-D01"),
    "Q6 only assignment ends mid-trip": _projects("CL-D02", "2026-07-13", "2026-07-15"),
    "Q6 assignment that ends on the return day": _projects("CL-D02", "2026-07-13", "2026-07-14", "PRJ-D02"),
    "Q6 assignment that starts after departure": _projects("CL-D01", "2026-06-30", "2026-07-02", "PRJ-D01"),
    "Q6 assigned project of another client": _projects(
        "CL-D01", "2026-07-13", "2026-07-14", "PRJ-D01", "PRJ-D11"
    ),
    # Q7 takes no parameter, so one answer shows every case: a shared source with a quote, the task's own
    # source with none, an ID in both scopes once, no row for DEC-2 or for the source only task B holds.
    "Q7 sources of this task's decisions": (
        port.TaskCitations(),
        "Q7",
        {},
        [
            {
                "decision_id": "DEC-1",
                "claim": TRAVEL_CLAIM,
                "source_id": "AQ-TIME-2026",
                "quote": POLICY_QUOTE,
            },
            {"decision_id": "DEC-1", "claim": TRAVEL_CLAIM, "source_id": "NT-D001", "quote": None},
            {"decision_id": "DEC-1", "claim": TRAVEL_CLAIM, "source_id": "CITY-DFW", "quote": None},
        ],
    ),
}


def in_order(rows: Rows) -> Rows:
    return sorted(rows, key=lambda row: repr(sorted(row.items())))


def _day(text: str | None) -> date | None:
    return date.fromisoformat(text) if text else None


def load(store: SqliteGraphStore, graph: Graph) -> None:
    """Put the plain rows through the port: 'ref' rows as reference, the rest through their task's handle."""
    for scope, node_id, node_type, props in graph.nodes:
        node = port.Node.model_validate({"id": node_id, "type": node_type, "props": props})
        if scope == "ref":
            store.put_reference(node)
        else:
            store.task(scope, EMPLOYEE).put_node(node)
    for scope, src, edge_type, dst, starts, ends, props in graph.edges:
        edge = port.Edge.model_validate(
            {
                "src": src,
                "type": edge_type,
                "dst": dst,
                "valid_from": _day(starts),
                "valid_to": _day(ends),
                "props": props,
            }
        )
        if scope == "ref":
            store.put_reference(edge)
        else:
            store.task(scope, EMPLOYEE).put_edge(edge)
