"""Which client, event and pending request a request means. Every value is invented."""

import json
from datetime import date
from typing import Any

import pytest

from core import contracts as c
from core import records as r
from tests.workflows.travel.world import CITIES, ORRERY, event, request
from workflows.travel.match import business_event, named, pending_request, words_that_name

NAMES = {"CL-O": ("Orrery Glass",), "CL-T": ("Tallow",), "CL-W": ("Tallow Works",)}
CHANGE = c.TravelIntent(kind="change")


def _typed[RecordT: r.Record](shape: type[RecordT], *rows: Any) -> list[RecordT]:
    return [shape.model_validate_json(json.dumps(row)) for row in rows]


def _event_among(*events: dict[str, Any]) -> str | None:
    clients, cities = _typed(r.Client, ORRERY), _typed(r.City, *CITIES)
    found = business_event(_typed(r.CalendarEvent, *events), "Quillon", clients, cities, date(2031, 3, 3))
    return found.event_id if found else None


# ---------- named ----------
def test_named_extra_words_around_a_name_do_not_hide_it() -> None:
    assert named("the orrery glass people", NAMES) == "CL-O"


def test_named_part_of_one_name_gives_its_record() -> None:
    assert named("Orrery", NAMES) == "CL-O"


def test_named_words_that_fit_two_names_give_none() -> None:
    assert named("Tallow Works", NAMES) is None


def test_named_name_inside_a_longer_word_is_not_that_name() -> None:
    assert named("Tallowfield", {"CL-T": ("Tallow",)}) is None


def test_named_no_words_give_none_even_with_one_record() -> None:
    assert named(None, {"CL-T": ("Tallow",)}) is None


# ---------- words_that_name ----------
def test_words_that_name_a_record_are_the_longest_ones_as_they_were_written() -> None:
    names = ("PRJ-1", "Orrery", "Orrery Glass Works")

    assert words_that_name("Charge it to ORRERY glass works, thanks.", names) == "ORRERY glass works"


def test_words_that_name_no_record_are_none() -> None:
    assert words_that_name("Charge it to the Orreryville job.", ("Orrery",)) is None


# ---------- the event ----------
@pytest.mark.parametrize(
    "changed",
    [
        {"private": True, "title": None, "location": None, "organizer": None, "attendees": []},
        {"response": "declined"},
        {"status": "canceled"},
        {"day": "2031-03-02"},
    ],
    ids=["private", "declined", "canceled", "before the service date"],
)
def test_event_that_will_not_take_place_for_the_employee_is_not_the_trip(changed: dict[str, Any]) -> None:
    assert _event_among(event("EV-NO", **{"day": "2031-03-18", **changed}), event()) == "EV-1"


def test_event_with_the_client_in_another_city_is_not_the_trip() -> None:
    assert _event_among(event(location="Our office, Rookhope")) is None


def test_event_of_someone_else_in_no_named_place_is_not_the_trip() -> None:
    assert _event_among(event(organizer="cy@other.example", location="Room 4")) is None


def test_event_at_the_destination_is_preferred_to_a_call_with_the_client() -> None:
    assert _event_among(event("EV-CALL", day="2031-03-18", location=None), event()) == "EV-1"


def test_two_events_that_fit_equally_well_give_none() -> None:
    assert _event_among(event(), event("EV-2", day="2031-03-21")) is None


# ---------- the pending request ----------
def test_pending_request_named_in_the_words_is_the_one() -> None:
    held = _typed(r.TravelRequest, request("TR-1"), request("TR-2"))
    intent = c.TravelIntent(kind="change", request_ref_mention="request TR-2")

    found = pending_request(intent, held, None)

    assert found is not None
    assert found.request_id == "TR-2"


def test_pending_request_to_the_named_city_is_the_one() -> None:
    held = _typed(r.TravelRequest, request("TR-1"), request("TR-2", destination_city="Rookhope"))

    found = pending_request(CHANGE, held, "Rookhope")

    assert found is not None
    assert found.request_id == "TR-2"


def test_pending_request_that_was_decided_is_not_changed() -> None:
    assert pending_request(CHANGE, _typed(r.TravelRequest, request(state="approved")), None) is None


def test_two_pending_requests_that_fit_give_none() -> None:
    assert pending_request(CHANGE, _typed(r.TravelRequest, request("TR-1"), request("TR-2")), None) is None
