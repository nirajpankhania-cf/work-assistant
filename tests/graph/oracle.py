"""Plain-Python cross-check of the graph queries Q1 to Q7.

Written from the design prose alone, without reading the SQL, so that agreement between the two is
evidence the SQL is right. Plain loops over lists; no sqlite.
"""

from collections.abc import Callable
from typing import Any, NamedTuple

type Props = dict[str, object]
type Node = tuple[str, str, str, Props]
type Edge = tuple[str, str, str, str, str | None, str | None, Props]
type Row = tuple[object, ...]

REF = "ref"


class Graph(NamedTuple):
    nodes: list[Node]
    edges: list[Edge]


def _nodes(graph: Graph, scope: str, node_type: str) -> list[tuple[str, Props]]:
    return [(id_, props) for s, id_, t, props in graph.nodes if s == scope and t == node_type]


def _edges(graph: Graph, scope: str, edge_type: str) -> list[Edge]:
    return [e for e in graph.edges if e[0] == scope and e[2] == edge_type]


def _str(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _in_force(valid_from: object, valid_to: object, day: str) -> bool:
    start, end = _str(valid_from), _str(valid_to)
    return start is not None and start <= day and (valid_to is None or (end is not None and end >= day))


def _closure(start: set[str], links: list[Edge]) -> set[str]:
    reached = set(start)
    frontier = list(start)
    while frontier:
        current = frontier.pop()
        for _, src, _, dst, _, _, _ in links:
            if src == current and dst not in reached:
                reached.add(dst)
                frontier.append(dst)
    return reached


def _sorted(rows: list[Any]) -> list[Row]:
    return sorted(rows)


def q1(graph: Graph, task: str, *, employee: str, project: str, day: str) -> list[Row]:
    assigned = any(
        src == employee and dst == project and _in_force(vf, vt, day)
        for _, src, _, dst, vf, vt, _ in _edges(graph, task, "ASSIGNED_TO")
    )
    if not assigned:
        return []
    funding = {src for _, src, _, dst, _, _, _ in _edges(graph, REF, "FUNDS") if dst == project}
    reachable = _closure(funding, _edges(graph, REF, "SUCCEEDED_BY"))
    valid = {
        id_
        for id_, props in _nodes(graph, REF, "Code")
        if _in_force(props.get("valid_from"), props.get("valid_to"), day)
    }
    return _sorted([(code,) for code in reachable & valid])


def q1b(graph: Graph, task: str, *, day: str) -> list[Row]:
    def contains_day(props: Props) -> bool:
        depart, back = _str(props.get("depart_date")), _str(props.get("return_date"))
        return depart is not None and back is not None and depart <= day <= back

    approved = {
        id_
        for id_, props in _nodes(graph, task, "TravelRequest")
        if props.get("state") == "approved" and contains_day(props)
    }
    return _sorted(
        [(code, src) for _, src, _, code, _, _, _ in _edges(graph, task, "CHARGED_TO") if src in approved]
    )


def q2a(graph: Graph, task: str, *, monday: str, friday: str) -> list[Row]:
    cancelled = {dst for _, _, _, dst, _, _, _ in _edges(graph, task, "CANCELS")}
    corroborating = {src for _, src, _, _, _, _, _ in _edges(graph, task, "CORROBORATES")}
    settled = {
        dst
        for _, _, _, dst, _, _, props in _edges(graph, task, "SETTLES")
        if props.get("disposition") is not None and props.get("disposition") not in ("undecided", "generic")
    }
    rows: list[Row] = []
    for id_, props in _nodes(graph, task, "CalendarEvent"):
        day = _str(props.get("day"))
        response, status = props.get("response"), props.get("status")
        is_hold = props.get("is_hold") in (1, True)
        if (
            day is not None
            and monday <= day <= friday
            and props.get("private") in (0, False)
            and response is not None
            and response != "declined"
            and status is not None
            and status != "canceled"
            and id_ not in cancelled
            and (is_hold or id_ not in corroborating)
            and id_ not in settled
        ):
            rows.append((id_,))
    return _sorted(rows)


def q2b(graph: Graph, task: str) -> list[Row]:
    totals: dict[tuple[object, object], int] = {}
    for _, props in _nodes(graph, task, "Session"):
        code, minutes = props.get("code"), props.get("minutes")
        if props.get("category") == "not_work" or code is None:
            continue
        key = (props.get("day"), code)
        added = int(minutes) if isinstance(minutes, int | float | str) else 0
        totals[key] = totals.get(key, 0) + added
    return _sorted([(day, code, minutes) for (day, code), minutes in totals.items()])


def q3(graph: Graph, task: str, *, employee: str, resource: str) -> list[Row]:
    direct = {dst for _, src, _, dst, _, _, _ in _edges(graph, task, "MEMBER_OF") if src == employee}
    groups = _closure(direct, _edges(graph, REF, "MEMBER_OF"))
    rows: list[Row] = [
        (props.get("level"), props.get("grant_id"))
        for _, src, _, dst, _, _, props in _edges(graph, task, "GRANTS")
        if src == employee and dst == resource
    ]
    rows += [
        (props.get("level"), src)
        for _, src, _, dst, _, _, props in _edges(graph, REF, "GRANTS")
        if src in groups and dst == resource
    ]
    return _sorted(rows)


def q4(graph: Graph, task: str, *, resource: str, request_date: str) -> list[Row]:
    del task
    candidates = [
        (valid_from, props.get("queue"), dst)
        for _, src, _, dst, valid_from, _, props in _edges(graph, REF, "OWNED_BY")
        if src == resource and valid_from is not None and valid_from <= request_date
    ]
    if not candidates:
        return []
    latest = max(c[0] for c in candidates)
    _, queue, owner = min((c for c in candidates if c[0] == latest), key=lambda c: c[2])
    return [(queue, owner)]


def q5_ticket(graph: Graph, task: str, *, resource: str) -> list[Row]:
    about = {src for _, src, _, dst, _, _, _ in _edges(graph, task, "ABOUT") if dst == resource}
    return _sorted(
        [
            (id_, props.get("state"), props.get("ticket_type"), props.get("access_level"), props.get("queue"))
            for id_, props in _nodes(graph, task, "Ticket")
            if props.get("state") in ("pending_owner_approval", "open_service_desk") and id_ in about
        ]
    )


def q5_trip(
    graph: Graph,
    task: str,
    *,
    request_ref: str | None,
    destination_city: str | None,
    depart_date: str | None,
    return_date: str | None,
) -> list[Row]:
    def same_trip(props: Props) -> bool:
        return (
            destination_city is not None
            and depart_date is not None
            and return_date is not None
            and props.get("destination_city") == destination_city
            and props.get("depart_date") == depart_date
            and props.get("return_date") == return_date
        )

    return _sorted(
        [
            (
                id_,
                props.get("option_id"),
                props.get("estimate_usd"),
                props.get("charge_code"),
                props.get("state"),
            )
            for id_, props in _nodes(graph, task, "TravelRequest")
            if props.get("state") in ("pending_manager", "pending_exception_approval")
            and ((request_ref is not None and id_ == request_ref) or same_trip(props))
        ]
    )


def q5_timesheet(graph: Graph, task: str, *, monday: str) -> list[Row]:
    return _sorted(
        [
            (id_, props.get("state"))
            for id_, props in _nodes(graph, task, "Timesheet")
            if props.get("week_start") == monday
        ]
    )


def q6(
    graph: Graph, task: str, *, employee: str, client_id: str, depart_date: str, return_date: str
) -> list[Row]:
    projects = {src for _, src, _, dst, _, _, _ in _edges(graph, REF, "FOR_CLIENT") if dst == client_id}
    covered = {
        dst
        for _, src, _, dst, vf, vt, _ in _edges(graph, task, "ASSIGNED_TO")
        if src == employee
        and dst in projects
        and vf is not None
        and vf <= depart_date
        and (vt is None or vt >= return_date)
    }
    return _sorted([(project,) for project in covered])


def q7(graph: Graph, task: str) -> list[Row]:
    claims = {id_: props.get("claim") for id_, props in _nodes(graph, task, "Decision")}
    reachable = {id_ for scope, id_, _, _ in graph.nodes if scope in (REF, task)}
    rows = [
        (src, claims[src], dst, props.get("quote"))
        for _, src, _, dst, _, _, props in _edges(graph, task, "SUPPORTED_BY")
        if src in claims and dst in reachable
    ]
    return sorted(rows, key=repr)


ORACLE: dict[str, Callable[..., list[Row]]] = {
    "Q1": q1,
    "Q1b": q1b,
    "Q2a": q2a,
    "Q2b": q2b,
    "Q3": q3,
    "Q4": q4,
    "Q5_ticket": q5_ticket,
    "Q5_trip": q5_trip,
    "Q5_timesheet": q5_timesheet,
    "Q6": q6,
    "Q7": q7,
}
