"""The assessors' labels, where one label is one query's answer.

Only the records each query reads are loaded, by hand, from the development data. Labels that need
sessions, itineraries or the access table are not checked here. They need the builder.
"""

from datetime import date
from typing import Any

import pytest

from core.graph.sqlite_store import SqliteGraphStore
from core.ports.graph_store import Edge, Node, OpenTicket, OwnerQueue, PendingTrip
from tests.contracts.support import LABELS, WORLD, service_raw

TASKS = {task["task_id"]: task for task in WORLD["tasks"]}
IT = sorted(task_id for task_id, label in LABELS.items() if label["workflow"] == "it")
ACCESS_REQUESTS = [task_id for task_id in IT if LABELS[task_id]["facts"]["ticket_type"] == "access_request"]
TRAVEL = sorted(task_id for task_id, label in LABELS.items() if label["workflow"] == "travel")


def _own(records: str, task_id: str) -> list[dict[str, Any]]:
    return [r for r in WORLD[records].values() if r["employee_id"] == TASKS[task_id]["employee_id"]]


def test_the_labels_checked_here_are_the_ones_expected() -> None:
    # Guards the data. If the label file changes shape these lists go empty,
    # and every test below would pass for nothing.
    assert (len(ACCESS_REQUESTS), len(IT), len(TRAVEL)) == (9, 12, 14)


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
