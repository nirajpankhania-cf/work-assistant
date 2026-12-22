"""The Travel agent (ARCHITECTURE.md §4.3 steps 3 to 7): what gather found, priced and put to the rules."""

import json
from collections.abc import Callable

from core.contracts import Id, Preferences
from core.orchestration.registry import SpecialistInput
from core.ports.graph_store import ChargeCode, TaskGraph, TripProjects
from core.records import CalendarEvent, City, Employee, Record
from core.report.outcome import IN_FORCE
from workflows.travel.cite import cite
from workflows.travel.evidence import Found, found_for
from workflows.travel.proposal import TravelProposal, Trip, no_trip, priced
from workflows.travel.quotes import Wait, options, quotes_for
from workflows.travel.rules import choose, fits, itinerary, limit


def specialist(policies: tuple[Id, ...], wait: Wait) -> Callable[[SpecialistInput], TravelProposal]:
    """`policies` are the IDs of the policies that govern a trip, as the caller read them."""

    def propose_trip(given: SpecialistInput) -> TravelProposal:
        graph, task_id = given.graph, given.frame.task_id
        in_force = tuple(p for p in policies if graph.node(p).props.get("status") == IN_FORCE)
        found = found_for(graph, task_id)
        if found.event_id is None or found.city_id is None:
            return _cited(no_trip(task_id), graph, task_id, policies=in_force)
        event = _record(graph, found.event_id, CalendarEvent)
        city = _record(graph, found.city_id, City)
        trip = _trip(given, event, city)
        sources = {
            "policies": in_force,
            "trip": (found.event_id, found.city_id),
            "preferences": (found.preference_id,) if found.preference_id else (),
        }
        call = quotes_for(trip.employee_id, trip.origin, trip.destination, trip.dates)
        offered = options(given.service, graph, call)
        preferences = found.preferences or Preferences(source_id=trip.employee_id, prefer_refundable=False)
        ceiling = limit(city, given.policy)
        fitting = [each for each in offered if fits(each, trip.dates, event, given.policy, preferences)]
        choice = choose(fitting, ceiling, preferences.prefer_refundable) if ceiling is not None else None
        assert ceiling is not None and choice is not None
        proposal = priced(trip, choice, ceiling, _charge_code(graph, found, trip))
        sources |= {"option": (choice.option.option_id,)}
        return _cited(proposal, graph, task_id, **sources)

    return propose_trip


def _trip(given: SpecialistInput, event: CalendarEvent, city: City) -> Trip:
    frame, graph = given.frame, given.graph
    return Trip(
        task_id=frame.task_id,
        employee_id=frame.employee_id,
        origin=_record(graph, frame.employee_id, Employee).home_office,
        destination=city.city,
        meeting=event.day,
        dates=itinerary(event, given.policy),
    )


def _charge_code(graph: TaskGraph, found: Found, trip: Trip) -> Id:
    dates = {"depart_date": trip.dates.depart_date, "return_date": trip.dates.return_date}
    rows = [row for each in found.client_ids for row in graph.query(TripProjects(client_id=each, **dates))]
    codes = graph.query(ChargeCode(project_id=rows[0].project_id, day=trip.meeting))
    return codes[0].code


def _record[RecordT: Record](graph: TaskGraph, record_id: Id, shape: type[RecordT]) -> RecordT:
    return shape.model_validate_json(json.dumps(graph.node(record_id).props))


def _cited(
    proposal: TravelProposal, graph: TaskGraph, task_id: Id, **sources: tuple[Id, ...]
) -> TravelProposal:
    return proposal.model_copy(update={"decisions": cite(graph, task_id, sources)})
