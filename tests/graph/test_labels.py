"""The assessors' labels, where one label is one query's answer.

Only the records each query reads are loaded, by hand, from the development data. Labels that need
sessions, itineraries or the access table are not checked here. They need the builder.

Q1b is a weak check: the label lists the trip's code among the day's entries, and the employee also
charges project time to that code, so the label does not single out the travel minutes.
"""

from datetime import date
from typing import Any

import pytest

from core.graph.sqlite_store import SqliteGraphStore
from core.ports.graph_store import (
    ChargeCode,
    Edge,
    Node,
    OpenTicket,
    OwnerQueue,
    PendingTrip,
    TravelDayCode,
    TripProjects,
)
from tests.contracts.support import LABELS, WORLD, service_raw

TASKS = {task["task_id"]: task for task in WORLD["tasks"]}
IT = sorted(task_id for task_id, label in LABELS.items() if label["workflow"] == "it")
ACCESS_REQUESTS = [task_id for task_id in IT if LABELS[task_id]["facts"]["ticket_type"] == "access_request"]
TRAVEL = sorted(task_id for task_id, label in LABELS.items() if label["workflow"] == "travel")
# Two of the employee's projects are for the trip's client, so the code came from an answer or stayed open.
CODE_ASKED = ["WA-D011", "WA-D021"]
CODE_FROM_ONE_PROJECT = [task_id for task_id in TRAVEL if task_id not in CODE_ASKED]
CLIENT_IN = {client["site"]["city"]: client["client_id"] for client in WORLD["clients"].values()}
# Each day of an approved trip of an employee whose timesheet label is a travel-day one.
TRAVEL_DAYS = sorted(
    (task_id, day)
    for task_id, label in LABELS.items()
    if label["typology"] == "ts_travel_day"
    for request in WORLD["travel_requests"].values()
    if request["employee_id"] == TASKS[task_id]["employee_id"] and request["state"] == "approved"
    for day in sorted({request["depart_date"], request["return_date"]})
)


def _own(records: str, task_id: str) -> list[dict[str, Any]]:
    return [r for r in WORLD[records].values() if r["employee_id"] == TASKS[task_id]["employee_id"]]


def test_the_labels_checked_here_are_the_ones_expected() -> None:
    # Guards the data. If the label file changes shape these lists go empty,
    # and every test below would pass for nothing.
    assert (len(ACCESS_REQUESTS), len(IT), len(TRAVEL), len(TRAVEL_DAYS)) == (9, 12, 14, 4)


@pytest.mark.parametrize("task_id", ACCESS_REQUESTS, ids=ACCESS_REQUESTS)
def test_q4_owner_queue_is_the_labelled_queue_of_an_access_request(
    store: SqliteGraphStore, task_id: str
) -> None:
    facts, task = LABELS[task_id]["facts"], TASKS[task_id]
    for owner in WORLD["resources"][facts["resource_id"]]["owner_history"]:
        owned = Edge(
            src=facts["resource_id"],
            type="OWNED_BY",
            dst=owner["owner_id"],
            valid_from=date.fromisoformat(owner["effective"]),
            props={"queue": owner["queue"]},
        )
        store.put_reference(owned)
    question = OwnerQueue(
        resource_id=facts["resource_id"], request_date=date.fromisoformat(task["received_at"][:10])
    )

    rows = store.task(task_id, task["employee_id"]).query(question)

    assert [row.queue for row in rows] == [facts["queue"]]


@pytest.mark.parametrize("task_id", IT, ids=IT)
def test_q5_ticket_is_the_labelled_existing_ticket(store: SqliteGraphStore, task_id: str) -> None:
    facts = LABELS[task_id]["facts"]
    graph = store.task(task_id, TASKS[task_id]["employee_id"])
    for ticket in _own("tickets", task_id):
        graph.put_node(Node(id=ticket["ticket_id"], type="Ticket", props=ticket, raw=service_raw(ticket)))
        graph.put_edge(Edge(src=ticket["ticket_id"], type="ABOUT", dst=ticket["resource_id"]))

    rows = graph.query(OpenTicket(resource_id=facts["resource_id"]))

    assert [row.ticket_id for row in rows] == [t for t in [facts["existing_ticket"]] if t]


@pytest.mark.parametrize("task_id", TRAVEL, ids=TRAVEL)
def test_q5_trip_for_the_labelled_trip_is_the_labelled_request(store: SqliteGraphStore, task_id: str) -> None:
    facts = LABELS[task_id]["facts"]
    graph = store.task(task_id, TASKS[task_id]["employee_id"])
    for request in _own("travel_requests", task_id):
        graph.put_node(
            Node(id=request["request_id"], type="TravelRequest", props=request, raw=service_raw(request))
        )
    question = PendingTrip(
        request_ref=None,
        destination_city=facts["destination_city"],
        depart_date=date.fromisoformat(facts["depart_date"]),
        return_date=date.fromisoformat(facts["return_date"]),
    )

    rows = graph.query(question)

    assert [row.request_id for row in rows] == [r for r in [facts["request_ref"]] if r]


def _put_projects_and_codes(store: SqliteGraphStore) -> None:
    for project in WORLD["projects"].values():
        store.put_reference(Edge(src=project["project_id"], type="FOR_CLIENT", dst=project["client_id"]))
    for code in WORLD["codes"].values():
        dates = {"valid_from": code["valid_from"], "valid_to": code["valid_to"]}
        store.put_reference(Node(id=code["code"], type="Code", props=dates))
        if code["project_id"]:
            store.put_reference(Edge(src=code["code"], type="FUNDS", dst=code["project_id"]))


def _trip_projects(store: SqliteGraphStore, task_id: str) -> tuple[str, ...]:
    """Q6 for the labelled trip, with the employee's assignments loaded. The client is the one sited there."""
    facts, employee = LABELS[task_id]["facts"], TASKS[task_id]["employee_id"]
    graph = store.task(task_id, employee)
    for assignment in _own("assignments", task_id):
        graph.put_edge(
            Edge(
                src=employee,
                type="ASSIGNED_TO",
                dst=assignment["project_id"],
                valid_from=date.fromisoformat(assignment["start"]),
                valid_to=date.fromisoformat(assignment["end"]) if assignment["end"] else None,
            )
        )
    question = TripProjects(
        client_id=CLIENT_IN[facts["destination_city"]],
        depart_date=date.fromisoformat(facts["depart_date"]),
        return_date=date.fromisoformat(facts["return_date"]),
    )
    return tuple(row.project_id for row in graph.query(question))


@pytest.mark.parametrize("task_id", CODE_FROM_ONE_PROJECT, ids=CODE_FROM_ONE_PROJECT)
def test_q6_single_project_resolves_through_q1_to_the_labelled_charge_code(
    store: SqliteGraphStore, task_id: str
) -> None:
    facts = LABELS[task_id]["facts"]
    _put_projects_and_codes(store)
    (project,) = _trip_projects(store, task_id)
    question = ChargeCode(project_id=project, day=date.fromisoformat(facts["depart_date"]))

    rows = store.task(task_id, TASKS[task_id]["employee_id"]).query(question)

    assert [row.code for row in rows] == [facts["charge_code"]]


@pytest.mark.parametrize("task_id", CODE_ASKED, ids=CODE_ASKED)
def test_q6_gives_two_projects_where_the_label_needed_an_answer_about_the_code(
    store: SqliteGraphStore, task_id: str
) -> None:
    _put_projects_and_codes(store)

    projects = _trip_projects(store, task_id)

    assert len(projects) == 2


@pytest.mark.parametrize(("task_id", "day"), TRAVEL_DAYS, ids=[f"{t} {d}" for t, d in TRAVEL_DAYS])
def test_q1b_code_for_a_day_of_the_approved_trip_is_a_code_the_label_charges_that_day(
    store: SqliteGraphStore, task_id: str, day: str
) -> None:
    charged_that_day = {e["code"] for e in LABELS[task_id]["facts"]["entries"] if e["day"] == day}
    graph = store.task(task_id, TASKS[task_id]["employee_id"])
    for request in _own("travel_requests", task_id):
        graph.put_node(
            Node(id=request["request_id"], type="TravelRequest", props=request, raw=service_raw(request))
        )
        graph.put_edge(Edge(src=request["request_id"], type="CHARGED_TO", dst=request["charge_code"]))

    rows = graph.query(TravelDayCode(day=date.fromisoformat(day)))

    assert [row.code in charged_that_day for row in rows] == [True]
