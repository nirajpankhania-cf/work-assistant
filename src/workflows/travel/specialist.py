"""The Travel agent (ARCHITECTURE.md §4.3 steps 3 to 7): what gather found, priced and put to the rules."""

import json
from collections.abc import Callable, Mapping

from core.contracts import About, Id, Preferences, Shape
from core.orchestration.handover import answer_pointer
from core.orchestration.registry import SpecialistInput
from core.ports.graph_store import ChargeCode, Node, PendingTrip, TaskGraph, TripProjects, UnknownNode
from core.records import CalendarEvent, City, Employee, Project, Record, TravelRequest
from core.report.outcome import IN_FORCE
from workflows.travel.cite import cite
from workflows.travel.evidence import Found, found_for
from workflows.travel.match import named, words_that_name
from workflows.travel.proposal import TravelProposal, Trip, no_trip, priced, uncoded, unpriced
from workflows.travel.quotes import Wait, options, quotes_for, requote_of
from workflows.travel.rules import Itinerary, choose, fits, itinerary, limit


def specialist(policies: tuple[Id, ...], wait: Wait) -> Callable[[SpecialistInput], TravelProposal]:
    """`policies` are the IDs of the policies that govern a trip, as the caller read them."""

    def propose_trip(given: SpecialistInput) -> TravelProposal:
        graph, task_id = given.graph, given.frame.task_id
        in_force = tuple(p for p in policies if graph.node(p).props.get("status") == IN_FORCE)
        found = found_for(graph, task_id)
        picked: dict[Id, tuple[str | None, ...]] = {}
        if found.preference_id is not None:
            picked[found.preference_id] = _wishes(found)
        if found.event_id is None or found.city_id is None:
            return _cited(no_trip(task_id), graph, task_id, {}, policies=in_force)
        event = _record(graph, found.event_id, CalendarEvent)
        city = _record(graph, found.city_id, City)
        trip = _trip(given, found, event, city)
        if trip is None:
            return _cited(no_trip(task_id), graph, task_id, {}, policies=in_force)
        sources = {
            "policies": in_force,
            "trip": (found.event_id, found.city_id),
            "preferences": (found.preference_id,) if found.preference_id else (),
            "request": (trip.request_id,) if trip.request_id else (),
        }
        call = (
            requote_of(trip.request_id)
            if trip.request_id
            else quotes_for(trip.employee_id, trip.origin, trip.destination, trip.dates)
        )
        offered = options(given.service, graph, call, wait)
        if offered is None:
            return _cited(unpriced(trip, None), graph, task_id, picked, **sources)
        preferences = found.preferences
        if found.preference_id is None:
            preferences = Preferences(source_id=trip.employee_id, prefer_refundable=False)
        if preferences is None:
            return _cited(unpriced(trip, found.preference_id), graph, task_id, picked, **sources)
        ceiling = limit(city, given.policy)
        fitting = [each for each in offered if fits(each, trip.dates, event, given.policy, preferences)]
        choice = choose(fitting, ceiling, preferences.prefer_refundable) if ceiling is not None else None
        if ceiling is None or choice is None:
            return _cited(unpriced(trip, found.event_id), graph, task_id, picked, **sources)
        code, projects, answered = _charge_code(graph, found, trip)
        if answered is not None:
            picked[answered.id] = (answered.named,)
        proposal = priced(trip, choice, ceiling, code) if code else uncoded(trip, choice, projects)
        sources |= {"option": (choice.option.option_id,), "code": (answered.id,) if answered else ()}
        return _cited(proposal, graph, task_id, picked, **sources)

    return propose_trip


def _trip(given: SpecialistInput, found: Found, event: CalendarEvent, city: City) -> Trip | None:
    """The itinerary, and the pending request for the same trip if there is one. None: several fit."""
    frame, graph = given.frame, given.graph
    dates = itinerary(event, given.policy)
    if found.request_id is not None:
        request = _record(graph, found.request_id, TravelRequest)
        dates = Itinerary(request.depart_date, request.return_date)
    same = graph.query(
        PendingTrip(
            request_ref=found.request_id,
            destination_city=None if found.request_id else city.city,
            depart_date=None if found.request_id else dates.depart_date,
            return_date=None if found.request_id else dates.return_date,
        )
    )
    if len(same) > 1 or (found.request_id is not None and not same):
        return None
    return Trip(
        task_id=frame.task_id,
        employee_id=frame.employee_id,
        origin=_record(graph, frame.employee_id, Employee).home_office,
        destination=city.city,
        meeting=event.day,
        dates=dates,
        request_id=same[0].request_id if same else "",
    )


class _Answered(Shape):
    id: Id
    named: str | None  # the words in it that name the project


def _wishes(found: Found) -> tuple[str | None, ...]:
    """The words that state the preferences, in the order in which they bear on the choice: a limit that the
    rules hold every flight to, the refundable wish, and a limit that no code can check."""
    limits = found.preferences.constraints if found.preferences else ()
    timed = tuple(each.span.quote for each in limits if each.time is not None)
    return (*timed, found.refundable_quote, *(each.span.quote for each in limits if each.time is None))


def _charge_code(
    graph: TaskGraph, found: Found, trip: Trip
) -> tuple[Id | None, tuple[str, ...], _Answered | None]:
    """The code, or else the names of the projects to ask about. With them, the answer that was read."""
    if trip.request_id:  # a change keeps the code of its request
        return _record(graph, trip.request_id, TravelRequest).charge_code, (), None
    dates = {"depart_date": trip.dates.depart_date, "return_date": trip.dates.return_date}
    rows = [row for each in found.client_ids for row in graph.query(TripProjects(client_id=each, **dates))]
    projects = [_record(graph, row.project_id, Project) for row in rows]
    answer = _answer(graph, trip.task_id)
    chosen = projects[0].project_id if len(projects) == 1 else None
    words = None
    if len(projects) > 1 and answer is not None:
        names = {p.project_id: (p.project_id, p.name, *p.aliases) for p in projects}
        chosen = named(answer.raw, names)
        words = words_that_name(answer.raw or "", names[chosen]) if chosen else None
    codes = graph.query(ChargeCode(project_id=chosen, day=trip.meeting)) if chosen else ()
    code = codes[0].code if len(codes) == 1 else None
    asked = tuple(p.name for p in projects) if len(projects) > 1 and chosen is None else ()
    return code, asked, _Answered(id=answer.id, named=words) if answer else None


def _answer(graph: TaskGraph, task_id: Id) -> Node | None:
    try:
        pointer = graph.node(answer_pointer(About(type="task", id=task_id)))
    except UnknownNode:
        return None
    return graph.node(str(pointer.props["answer_id"]))


def _record[RecordT: Record](graph: TaskGraph, record_id: Id, shape: type[RecordT]) -> RecordT:
    return shape.model_validate_json(json.dumps(graph.node(record_id).props))


def _cited(
    proposal: TravelProposal,
    graph: TaskGraph,
    task_id: Id,
    picked: Mapping[Id, tuple[str | None, ...]],
    **sources: tuple[Id, ...],
) -> TravelProposal:
    return proposal.model_copy(update={"decisions": cite(graph, task_id, sources, picked)})
