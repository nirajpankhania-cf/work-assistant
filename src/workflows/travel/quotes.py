"""The fare engine's options for one itinerary, or for a pending request (ARCHITECTURE.md §4.3 step 4)."""

import json
from collections.abc import Callable, Mapping
from typing import Any

from core.contracts import Id
from core.ports.graph_store import Node, TaskGraph
from core.ports.service import ServiceFailure, ServiceRead, ServiceReader
from core.records import TravelOption, raw_text
from workflows.travel.rules import Itinerary

RETRIES = 5
LONGEST_WAIT = 30  # seconds, over all the retries of one read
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


def options(
    reader: ServiceReader, graph: TaskGraph, call: ServiceRead, wait: Wait
) -> list[TravelOption] | None:
    """Every option offered, each stored so that preflight and a citation find it. None: it is down."""
    body = _read(reader, call, wait)
    if body is None:
        return None
    offered = []
    for row in body["options"]:
        option = TravelOption.model_validate_json(json.dumps(row))
        props = option.model_dump(mode="json")
        graph.put_node(Node(id=option.option_id, type="Option", props=props, raw=raw_text(row)))
        offered.append(option)
    return offered


def _read(reader: ServiceReader, call: ServiceRead, wait: Wait) -> Mapping[str, Any] | None:
    """Only a read the engine asked to have again is made again."""
    waited = 0
    for _ in range(RETRIES):
        try:
            return reader.read(call)
        except ServiceFailure as failure:
            if failure.kind != "unavailable":
                raise
            pause = failure.retry_after or 1
        if waited + pause > LONGEST_WAIT:
            return None
        wait(pause)
        waited += pause
    try:
        return reader.read(call)
    except ServiceFailure as failure:
        if failure.kind != "unavailable":
            raise
        return None
