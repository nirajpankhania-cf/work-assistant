"""The draft that an employee was shown, as a table that a person can read."""

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from core.contracts import ITDraft, SealedDraft, TimesheetDraft, TravelDraft, TripExtras, WriteExtras
from core.report.kept import Kept, clock, count, day, words


@dataclass(frozen=True, slots=True)
class Draft:
    """The draft as a table. The first column names the line."""

    head: tuple[str, ...]  # empty: the lines need no heading
    lines: tuple[tuple[str, ...], ...]


def table(kept: Kept, draft: SealedDraft) -> Draft:
    """The fields the employee was shown, with names in place of codes."""
    match draft.material:
        case TimesheetDraft() as week:
            return _week(kept, week)
        case TravelDraft() as trip:
            return Draft((), tuple(_trip(kept, trip, draft.write_extras)))
        case ITDraft() as ticket:
            return Draft((), tuple(_ticket(kept, ticket)))


def _week(kept: Kept, week: TimesheetDraft) -> Draft:
    days = sorted({entry.day for entry in week.entries})
    codes = dict.fromkeys(entry.code for entry in week.entries)
    minutes = {(entry.code, entry.day): entry.minutes for entry in week.entries}

    def row(name: str, counted: list[int]) -> tuple[str, ...]:
        return (name, *(_hours(each) if each else "" for each in counted), _hours(sum(counted)))

    lines = [row(kept.charge(code), [minutes.get((code, on), 0) for on in days]) for code in codes]
    totals = [sum(minutes.get((code, on), 0) for code in codes) for on in days]
    return Draft(("", *(f"{on:%a} {on.day}" for on in days), "Total"), (*lines, row("Total", totals)))


def _hours(minutes: int) -> str:
    return f"{minutes // 60}:{minutes % 60:02}"


def _trip(kept: Kept, trip: TravelDraft, extras: WriteExtras) -> Iterator[tuple[str, str]]:
    if trip.request_id:
        yield "Changes", trip.request_id
    option, days = kept.nodes.get(trip.option_id), ("", "")
    if isinstance(extras, TripExtras):  # a change of a trip is sealed without its cities and days
        yield "Trip", f"{extras.origin_city} to {extras.destination_city}"
        days = (f"{day(extras.depart_date)}, ", f"{day(extras.return_date)}, ")
    for name, way, on in (("There", "outbound", days[0]), ("Back", "inbound", days[1])):
        times: Any = option.props.get(way) if option else None
        if times:
            yield name, f"{on}{clock(times['depart'])} to {clock(times['arrive'])}"
    if option is None:
        yield "Option", trip.option_id
    lodging: Any = option.props.get("lodging") if option else None
    if lodging:
        yield "Hotel", count(lodging["nights"], "night")
    yield "Estimate", f"USD {trip.estimate_usd}"
    yield "Charged to", kept.charge(trip.charge_code)
    if trip.exception:
        yield "Exception", "asked for"


def _ticket(kept: Kept, ticket: ITDraft) -> Iterator[tuple[str, str]]:
    yield "Ticket", "report of a problem" if ticket.ticket_type == "incident" else words(ticket.ticket_type)
    if ticket.existing_ticket:
        yield "Adds to", ticket.existing_ticket
    yield "For", kept.resource(ticket.resource_id)
    yield "Access", ticket.access_level
    yield "Goes to", ticket.queue
