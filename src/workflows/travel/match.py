"""Which client, city, event and pending request a travel request means. Pure: the caller makes the reads."""

import re
from collections.abc import Iterable, Mapping, Sequence
from datetime import date

from core.contracts import Id, TravelIntent
from core.records import CalendarEvent, City, Client, TravelRequest

PENDING = ("pending_manager", "pending_exception_approval")


def named(words: str | None, names: Mapping[Id, Iterable[str]]) -> Id | None:
    """The one record whose name the words hold, or else whose name holds the words. Never a guess."""
    if not words:
        return None
    said = words.casefold()
    known = [(record_id, name.casefold()) for record_id, each in names.items() for name in each]
    found = {record_id for record_id, name in known if holds(said, name)}
    found = found or {record_id for record_id, name in known if holds(name, said)}
    return found.pop() if len(found) == 1 else None


def holds(words: str, name: str) -> bool:
    """The name stands in the words whole, and not as part of a longer word."""
    return re.search(rf"(?<!\w){re.escape(name.casefold())}(?!\w)", words.casefold()) is not None


def words_that_name(text: str, names: Iterable[str]) -> str | None:
    """The longest of the names that stands in the text whole, as the text writes it."""
    found = (re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text, re.IGNORECASE) for name in names)
    return max((each[0] for each in found if each), key=len, default=None)


def pending_request(
    intent: TravelIntent, requests: Iterable[TravelRequest], city: str | None
) -> TravelRequest | None:
    """The one pending request a change is about: the one it names, or the only one that fits."""
    fitting = [each for each in requests if each.state in PENDING]
    if intent.request_ref_mention is not None:
        fitting = [each for each in fitting if holds(intent.request_ref_mention, each.request_id)]
    if city is not None:
        fitting = [each for each in fitting if each.destination_city == city]
    return fitting[0] if len(fitting) == 1 else None


def business_event(
    events: Iterable[CalendarEvent],
    destination: str,
    clients: Sequence[Client],
    cities: Iterable[City],
    first: date,
) -> CalendarEvent | None:
    """The one event the trip is for. With several that fit equally well, none is."""
    elsewhere = [each.city for each in cities if each.city != destination]
    domains = {client.email_domain.casefold() for client in clients}
    ranked: dict[tuple[bool, bool], list[CalendarEvent]] = {}
    for event in events:
        if event.private or event.response == "declined" or event.status == "canceled" or event.day < first:
            continue
        there = holds(event.location or "", destination)
        if not there and any(holds(event.location or "", city) for city in elsewhere):
            continue
        ranked.setdefault((_with(event, domains), there), []).append(event)
    for rank in ((True, True), (True, False), (False, True)):
        if rank in ranked:
            return ranked[rank][0] if len(ranked[rank]) == 1 else None
    return None


def _with(event: CalendarEvent, domains: set[str]) -> bool:
    people = (event.organizer or "", *event.attendees)
    return any(person.casefold().rpartition("@")[2] in domains for person in people)
