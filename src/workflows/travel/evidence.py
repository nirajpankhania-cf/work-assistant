"""What gather reads for a travel request, and where the specialist finds it (ARCHITECTURE.md §4.3 step 2).

No model is called here. Who reads the employee's preferences (M5) is an argument.
"""

import json
from collections.abc import Callable
from datetime import date, timedelta

from pydantic import JsonValue

from core.agents.evidence import is_quoted_from
from core.contracts import Id, Preferences, RequestFrame, Shape, TravelIntent
from core.graph.build import GraphBuilder, ReadFailed
from core.orchestration.handover import Evidence
from core.ports.graph_store import Node, TaskGraph
from core.ports.service import GetRoute, ServiceFailure, ServiceRead, ServiceReader
from core.records import CalendarEvent, City, Client, PreferenceNote, Record, TravelRequest
from workflows.travel.match import business_event, named, pending_request

WINDOW_DAYS = 14  # the most the service gives in one read
WINDOWS = 4
_CALENDAR: GetRoute = "/v1/employees/{id}/calendar"
_PREFERENCES: GetRoute = "/v1/employees/{id}/preferences"


class Stated(Shape):
    """What M5 read. The quote only serves a citation, so it never decides if a reading is valid (D-71)."""

    preferences: Preferences
    refundable_quote: str | None = None  # the words for or against a refundable fare


# M5. None when no reading is valid. The preferences are then unread, and no option is chosen.
PreferenceReader = Callable[[PreferenceNote], Stated | None]


class Found(Shape):
    """What the reads settled. None: the records name none, or more than one."""

    event_id: Id | None = None
    city_id: Id | None = None
    client_ids: tuple[Id, ...] = ()  # the clients the trip can be for
    request_id: Id | None = None  # the pending request a change is about
    preference_id: Id | None = None  # None: the employee has written none
    preferences: Preferences | None = None  # None with a preference_id: unread
    refundable_quote: str | None = None  # words of the preferences


def evidence(read_preferences: PreferenceReader) -> Evidence:
    def gather(reader: ServiceReader, builder: GraphBuilder, graph: TaskGraph, frame: RequestFrame) -> None:
        leave(graph, frame.task_id, _found(reader, builder, frame, read_preferences))

    return gather


def _found(
    reader: ServiceReader, builder: GraphBuilder, frame: RequestFrame, read_preferences: PreferenceReader
) -> Found:
    intent = frame.intent
    assert isinstance(intent, TravelIntent)
    clients = _rows(reader, ServiceRead(route="/v1/clients"), "clients", Client)
    cities = _rows(reader, ServiceRead(route="/v1/cities"), "cities", City)
    client_id = named(intent.client_mention, {each.client_id: (each.name,) for each in clients})
    city_id = named(intent.city_mention, {each.city_id: (each.city,) for each in cities})
    if (intent.client_mention and client_id is None) or (intent.city_mention and city_id is None):
        return Found()  # it names a client or a city that the records do not hold
    client = next((each for each in clients if each.client_id == client_id), None)
    destination = next((each.city for each in cities if each.city_id == city_id), None)
    destination = destination or (client.site.city if client else None)
    request = None
    if intent.kind == "change" or intent.request_ref_mention is not None:
        own = (("employee_id", frame.employee_id),)
        requests = _rows(
            reader, ServiceRead(route="/v1/travel/requests", query=own), "requests", TravelRequest
        )
        request = pending_request(intent, requests, destination)
        if request is None:
            return Found()
        destination = request.destination_city
    if destination is None:
        return Found()
    fitting = [client] if client else [each for each in clients if each.site.city == destination]
    windows = [(request.depart_date, request.return_date)] if request else _windows(frame.as_of)
    event = None
    for first, last in windows:
        events = _events(reader, builder, frame.employee_id, first, last)
        if event := business_event(events, destination, fitting, cities, first):
            break
    preference_id, stated = _preferences(reader, frame.employee_id, read_preferences)
    return Found(
        event_id=event.event_id if event else None,
        city_id=next((each.city_id for each in cities if each.city == destination), None),
        client_ids=tuple(each.client_id for each in fitting),
        request_id=request.request_id if request else None,
        preference_id=preference_id,
        preferences=stated.preferences if stated else None,
        refundable_quote=stated.refundable_quote if stated else None,
    )


def _windows(start: date) -> list[tuple[date, date]]:
    firsts = [start + timedelta(days=WINDOW_DAYS * count) for count in range(WINDOWS)]
    return [(first, first + timedelta(days=WINDOW_DAYS - 1)) for first in firsts]


def _events(
    reader: ServiceReader, builder: GraphBuilder, employee_id: Id, first: date, last: date
) -> list[CalendarEvent]:
    """Stored first, so that the event can be cited."""
    loaded = builder.load_window(first, last, ("calendar",))
    if isinstance(loaded, ReadFailed):
        raise ServiceFailure(loaded.kind, loaded.retry_after)
    window = (("from", first.isoformat()), ("to", last.isoformat()))
    return _rows(reader, ServiceRead(route=_CALENDAR, id=employee_id, query=window), "events", CalendarEvent)


def _preferences(
    reader: ServiceReader, employee_id: Id, read: PreferenceReader
) -> tuple[Id | None, Stated | None]:
    try:
        body = reader.read(ServiceRead(route=_PREFERENCES, id=employee_id))
    except ServiceFailure as failure:
        if failure.kind == "not_found":  # the employee has written none
            return None, None
        raise
    note = PreferenceNote.model_validate_json(json.dumps(body))
    return note.source_id, checked(read(note), note)


def checked(read: Stated | None, note: PreferenceNote) -> Stated | None:
    """The span rule (§2.2): a constraint stands only on words that are in the note. The refundable wish
    stands without its quote, and only loses it."""
    if read is None or read.preferences.source_id != note.source_id:
        return None
    spans = [each.span for each in read.preferences.constraints]
    if not all(s.source_id == note.source_id and is_quoted_from(s.quote, note.text) for s in spans):
        return None
    quote = read.refundable_quote
    kept = quote if quote is not None and is_quoted_from(quote, note.text) else None
    return Stated(preferences=read.preferences, refundable_quote=kept)


def _rows[RecordT: Record](
    reader: ServiceReader, call: ServiceRead, key: str, shape: type[RecordT]
) -> list[RecordT]:
    rows: JsonValue = reader.read(call)[key]
    assert isinstance(rows, list)
    return [shape.model_validate_json(json.dumps(row)) for row in rows]


def leave(graph: TaskGraph, task_id: Id, found: Found) -> None:
    graph.put_node(Node(id=_found_id(task_id), type="Finding", props=found.model_dump(mode="json")))


def found_for(graph: TaskGraph, task_id: Id) -> Found:
    return Found.model_validate_json(json.dumps(graph.node(_found_id(task_id)).props))


def _found_id(task_id: Id) -> Id:
    return f"{task_id}:trip:found"
