"""An invented company for the fast Travel tests: its records, a service that serves them, and a graph."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime, time
from pathlib import Path
from typing import Any

from core import contracts as c
from core import records as r
from core.graph.sqlite_store import SqliteGraphStore
from core.ports.graph_store import Edge, Node, TaskGraph
from core.ports.service import ServiceFailure, ServiceRead

Json = dict[str, Any]
POLICY = c.PolicyParams(
    limit_usd_by_tier=((2, 500),),
    same_day_departure_from=time(12),
    same_day_return_until=time(16),
    arrival_buffer_minutes=120,
    departure_buffer_minutes=90,
    service_desk_queue="Desk",
)
NOTE = {"source_id": "PREF-7", "employee_id": "E-7", "text": "No flights before nine, please."}
CITIES = [
    {"city_id": "C-Q", "city": "Quillon", "tier": 2, "airport": "QQQ"},
    {"city_id": "C-R", "city": "Rookhope", "tier": 2, "airport": "RRR"},
]
ORRERY = {
    "client_id": "CL-O",
    "name": "Orrery Glass",
    "email_domain": "orrery.example",
    "site": {"city": "Quillon"},
}
TALLOW = {
    "client_id": "CL-T",
    "name": "Tallow",
    "email_domain": "tallow.example",
    "site": {"city": "Rookhope"},
}


def event(event_id: str = "EV-1", day: str = "2031-03-20", **changed: Any) -> Json:
    """A meeting from 13:00 to 15:00 at the client's office, so the trip is out and back on the day."""
    return {
        "event_id": event_id,
        "day": day,
        "start": "13:00",
        "end": "15:00",
        "private": False,
        "response": "accepted",
        "status": "confirmed",
        "title": "Review",
        "location": "Orrery office, Quillon",
        "organizer": "bo@orrery.example",
        "attendees": ["ann@firm.example"],
        **changed,
    }


def option(option_id: str, fare: int, *, leaves: str = "08:00", refundable: bool = False) -> Json:
    return {
        "option_id": option_id,
        "outbound": {"depart": leaves, "arrive": "10:00"},
        "return": {"depart": "17:00", "arrive": "19:00"},
        "fare_usd": fare,
        "fare_refundable": refundable,
        "lodging": None,
        "ground_usd": 0,
    }


def request(request_id: str = "TR-1", day: str = "2031-03-20", **changed: Any) -> Json:
    return {
        "request_id": request_id,
        "origin_city": "Rookhope",
        "destination_city": "Quillon",
        "depart_date": day,
        "return_date": day,
        "option_id": "OPT-OLD",
        "estimate_usd": 200,
        "charge_code": "CODE-OLD",
        "exception": False,
        "state": "pending_manager",
        **changed,
    }


class Service:
    """Serves what it is given, and keeps what it was asked."""

    def __init__(
        self,
        *,
        events: tuple[Json, ...] = (),
        requests: tuple[Json, ...] = (),
        options: tuple[Json, ...] = (),
        requoted: tuple[Json, ...] = (),
        note: Json | None = NOTE,
        failures: tuple[ServiceFailure, ...] = (),
    ) -> None:
        self.events, self.requests, self.note = events, requests, note
        self.options, self.requoted = options, requoted
        self.failures = list(failures)  # what the fare engine answers first
        self.asked: list[ServiceRead] = []

    def read(self, call: ServiceRead) -> Json:
        self.asked.append(call)
        match call.route:
            case "/v1/clients":
                return {"clients": [ORRERY, TALLOW]}
            case "/v1/cities":
                return {"cities": CITIES}
            case "/v1/employees/{id}/calendar":
                window = dict(call.query)
                return {"events": [e for e in self.events if window["from"] <= e["day"] <= window["to"]]}
            case "/v1/employees/{id}/preferences":
                if self.note is None:
                    raise ServiceFailure("not_found")
                return self.note
            case "/v1/travel/requests":
                return {"requests": list(self.requests)}
            case "/v1/travel/quotes" | "/v1/travel/requests/{id}/requote":
                if self.failures:
                    raise self.failures.pop(0)
                new = call.route == "/v1/travel/quotes"
                return {"options": list(self.options if new else self.requoted)}
        raise AssertionError(f"no test reads {call.route}")

    def windows(self) -> list[Json]:
        return [dict(call.query) for call in self.asked if call.route == "/v1/employees/{id}/calendar"]


def frame(**intent: Any) -> c.RequestFrame:
    said = {"kind": "new", "client_mention": "Orrery Glass", **intent}
    return c.RequestFrame(
        task_id="T-7",
        employee_id="E-7",
        received_at=datetime(2031, 3, 3, 9),
        as_of=date(2031, 3, 3),
        intent=c.TravelIntent(**said),
    )


@contextmanager
def store_with(folder: Path, *, projects: tuple[str, ...], requests: tuple[Json, ...]) -> Iterator[Any]:
    """A graph as gather leaves it: the directory, one meeting, and the employee's projects and requests."""
    store = SqliteGraphStore(folder / "graph.sqlite")
    ann = {"employee_id": "E-7", "name": "Ann", "email": "ann@firm.example", "home_office": "Rookhope"}
    store.put_reference(Node(id="E-7", type="Employee", props={**ann, "manager_id": None}, raw="{}"))
    for city in CITIES:
        store.put_reference(_node("City", str(city["city_id"]), r.City, city))
    store.put_reference(_node("Client", "CL-O", r.Client, ORRERY))
    for policy, status in (("POL-NOW", "in_force"), ("POL-OLD", "superseded")):
        store.put_reference(Node(id=policy, type="Policy", props={"status": status}, raw="Policy text"))
    graph = store.task("T-7", "E-7")
    graph.put_node(_node("CalendarEvent", "EV-1", r.CalendarEvent, event()))
    graph.put_node(_node("Preference", "PREF-7", r.PreferenceNote, NOTE))
    for name in projects:
        _project(store, graph, name)
    for each in requests:
        graph.put_node(_node("TravelRequest", each["request_id"], r.TravelRequest, each))
    yield graph
    store.close()


def _project(store: SqliteGraphStore, graph: TaskGraph, name: str) -> None:
    """A project of Orrery Glass that the employee is on, with one code in force."""
    project_id, code = f"PRJ-{name}", f"CODE-{name}"
    project = {"project_id": project_id, "name": name, "aliases": [], "client_id": "CL-O"}
    store.put_reference(_node("Project", project_id, r.Project, project))
    store.put_reference(Edge(src=project_id, type="FOR_CLIENT", dst="CL-O"))
    row = {"code": code, "project_id": project_id, "valid_from": "2031-01-01", "valid_to": None}
    store.put_reference(_node("Code", code, r.Code, {**row, "successor": None}))
    store.put_reference(Edge(src=code, type="FUNDS", dst=project_id))
    graph.put_edge(Edge(src="E-7", type="ASSIGNED_TO", dst=project_id, valid_from=date(2031, 1, 1)))


def _node(kind: Any, node_id: str, shape: type[r.Record], record: Json) -> Node:
    text = json.dumps(record)
    return Node(
        id=node_id, type=kind, props=shape.model_validate_json(text).model_dump(mode="json"), raw=text
    )
