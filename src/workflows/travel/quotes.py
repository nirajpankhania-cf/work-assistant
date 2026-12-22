"""The fare engine's options for one itinerary, or for a pending request (ARCHITECTURE.md §4.3 step 4)."""

import json
from collections.abc import Callable, Mapping
from typing import Any

from core.contracts import Id
from core.ports.graph_store import Node, TaskGraph
from core.ports.service import ServiceRead, ServiceReader
from core.records import TravelOption, raw_text
from workflows.travel.rules import Itinerary

Wait = Callable[[int], None]


def quotes_for(employee_id: Id, origin: str, destination: str, trip: Itinerary) -> ServiceRead:
    itinerary = (
        ("employee_id", employee_id),
        ("origin", origin),
        ("destination", destination),
        ("depart", trip.depart_date.isoformat()),
        ("return", trip.return_date.isoformat()),
    )
    return ServiceRead(route="/v1/travel/quotes", query=itinerary)


def requote_of(request_id: Id) -> ServiceRead:
    return ServiceRead(route="/v1/travel/requests/{id}/requote", id=request_id)


def options(reader: ServiceReader, graph: TaskGraph, call: ServiceRead) -> list[TravelOption]:
    """Every option offered, each stored so that preflight and a citation find it."""
    body: Mapping[str, Any] = reader.read(call)
    offered = []
    for row in body["options"]:
        option = TravelOption.model_validate_json(json.dumps(row))
        props = option.model_dump(mode="json")
        graph.put_node(Node(id=option.option_id, type="Option", props=props, raw=raw_text(row)))
        offered.append(option)
    return offered
