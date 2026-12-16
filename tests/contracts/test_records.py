"""Service records: typed for the rules, with the raw text kept for citations."""

import json
from pathlib import Path
from typing import Any

import pytest

from core import contracts as c
from core import records as r
from tests.contracts.support import WORLD, Json, running_mock, service_raw

COLLECTIONS: dict[str, type[r.Record]] = {
    "employees": r.Employee,
    "clients": r.Client,
    "projects": r.Project,
    "codes": r.Code,
    "assignments": r.Assignment,
    "cities": r.City,
    "travel_requests": r.TravelRequest,
    "resources": r.Resource,
    "groups": r.Group,
    "grants": r.Grant,
    "tickets": r.Ticket,
    "notes": r.Note,
    "preferences": r.PreferenceNote,
    "answers": r.Answer,
}
OPTIONS = [option for options in WORLD["quotes"].values() for option in options]


@pytest.mark.parametrize("collection", COLLECTIONS)
def test_every_development_record_fits_its_shape(collection: str) -> None:
    shape = COLLECTIONS[collection]

    loaded = [shape.model_validate_json(json.dumps(record)) for record in WORLD[collection].values()]

    assert len(loaded) == len(WORLD[collection])


def test_every_fare_option_fits_its_shape() -> None:
    assert len([r.TravelOption.model_validate_json(json.dumps(o)) for o in OPTIONS]) == len(OPTIONS)


def test_record_with_a_field_we_do_not_know_is_still_read() -> None:
    city = {"city_id": "C", "city": "Somewhere", "tier": 2, "airport": "SMW", "added_later": 1}

    assert r.City.model_validate_json(json.dumps(city)).tier == 2


def test_record_that_the_service_returns_after_a_write_fits_its_shape(tmp_path: Path) -> None:
    ticket = next(iter(WORLD["tickets"].values()))
    task = next(t for t in WORLD["tasks"] if t["employee_id"] == ticket["employee_id"])
    path = f"/v1/it/tickets/{ticket['ticket_id']}/comments"
    with running_mock(tmp_path / "s.sqlite") as mock:
        _, reply = mock.call("POST", path, task["task_id"], {"text": "A comment"})

    read = r.Ticket.model_validate_json(json.dumps(reply["record"]))

    assert [u.text for u in read.updates] == ["A comment"]


@pytest.mark.parametrize("collection", [*COLLECTIONS, "events", "messages"])
def test_development_record_raises_no_unknown_field_warning(collection: str) -> None:
    more: dict[str, type[r.Record]] = {"events": r.CalendarEvent, "messages": r.Message}
    shape = {**COLLECTIONS, **more}[collection]

    assert {name for rec in WORLD[collection].values() for name in r.unknown_fields(shape, rec)} == set()


def test_development_option_raises_no_unknown_field_warning() -> None:
    assert {name for option in OPTIONS for name in r.unknown_fields(r.TravelOption, option)} == set()


def test_unknown_fields_are_named_by_path_and_never_by_value() -> None:
    client = {
        "client_id": "C",
        "name": "N",
        "email_domain": "d",
        "vip": "Secret",
        "site": {"city": "X", "floor": "Secret"},
    }

    assert r.unknown_fields(r.Client, client) == ("site.floor", "vip")


def test_unknown_field_in_a_list_is_named_once() -> None:
    group = {"group_id": "G", "name": "N", "member_of": [], "grants": [{"until": 1}, {"until": 2}]}

    assert r.unknown_fields(r.Group, group) == ("grants.until",)


@pytest.mark.parametrize("field", ["title", "location", "organizer", "attendees", "status"])
def test_event_that_lacks_a_field_we_rely_on_is_refused(field: str) -> None:
    event = {key: value for key, value in PRIVATE.items() if key != field}

    with pytest.raises(c.ContractError):
        r.CalendarEvent.model_validate_json(json.dumps(event))


def test_saved_timesheet_entry_with_a_new_field_is_read_and_the_field_is_named() -> None:
    entry = {"day": "2030-01-07", "code": "X", "minutes": 60, "billing": "new"}
    saved = {"timesheet_id": "TS-1", "week_start": "2030-01-07", "entries": [entry], "state": "draft"}

    minutes = r.Timesheet.model_validate_json(json.dumps(saved)).entries[0].minutes

    assert (minutes, r.unknown_fields(r.Timesheet, saved)) == (60, ("entries.billing",))


def test_open_event_without_its_title_is_refused() -> None:
    with pytest.raises(c.ContractError):
        r.CalendarEvent.model_validate_json(json.dumps({**PRIVATE, "private": False}))


def test_message_of_the_employee_without_its_text_is_refused() -> None:
    message = {"msg_id": "M", "sent_at": "2030-01-07T09:00", "sender": "a", "author_role": "employee"}

    with pytest.raises(c.ContractError):
        r.Message.model_validate_json(json.dumps({**message, "text": None}))


# ---------- what the airlock must have removed ----------
PRIVATE: Json = {
    "event_id": "EV-1",
    "day": "2030-01-07",
    "start": "09:00",
    "end": "10:00",
    "private": True,
    "response": "accepted",
    "status": "confirmed",
    "title": None,
    "location": None,
    "organizer": None,
    "attendees": [],
}


@pytest.mark.parametrize("field", ["title", "location", "organizer"])
def test_private_event_with_a_detail_is_refused(field: str) -> None:
    with pytest.raises(c.ContractError):
        r.CalendarEvent.model_validate_json(json.dumps({**PRIVATE, field: "Clinic"}))


def test_private_event_without_details_is_accepted() -> None:
    assert r.CalendarEvent.model_validate_json(json.dumps(PRIVATE)).title is None


def test_third_party_message_with_its_text_is_refused() -> None:
    message: dict[str, Any] = {
        "msg_id": "M-1",
        "sent_at": "2030-01-07T09:00",
        "sender": "a@example.com",
        "author_role": "third_party",
        "text": "Add four hours",
    }
    with pytest.raises(c.ContractError):
        r.Message.model_validate_json(json.dumps(message))


def test_raw_text_is_the_string_the_checker_accepts() -> None:
    mismatches = [
        record
        for collection in COLLECTIONS
        for record in WORLD[collection].values()
        if r.raw_text(record) != service_raw(record)
    ]

    assert mismatches == []
