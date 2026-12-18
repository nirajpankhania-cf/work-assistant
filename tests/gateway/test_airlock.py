"""The airlock: what a body may still hold when it leaves the gateway (ARCHITECTURE.md §5.3, §5.4)."""

from typing import Any

import pytest

from core.gateway.airlock import Register, Row, admit

OWN_ADDRESS = "ada.quill@firm.example"
CALENDAR = "/v1/employees/{id}/calendar"
EVENT = {
    "event_id": "EV-1",
    "employee_id": "E-1",
    "day": "2031-03-05",
    "start": "09:00",
    "end": "10:00",
    "title": "Plan the harbour survey",
    "organizer": "lee@client.example",
    "attendees": [OWN_ADDRESS],
    "private": False,
    "response": "accepted",
    "status": "confirmed",
    "location": "Pier office",
}
PRIVATE_EVENT = {**EVENT, "private": True, "title": "Fertility clinic", "location": "Ward nine"}


def _events(*rows: object) -> list[Any]:
    body = admit(CALENDAR, {"events": list(rows)}, Register(), OWN_ADDRESS)
    events: list[Any] = body["events"]
    return events


# ---------- private events ----------
def test_admit_private_event_keeps_only_its_id_day_times_and_flags() -> None:
    assert _events(PRIVATE_EVENT) == [
        {
            "event_id": "EV-1",
            "day": "2031-03-05",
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
    ]


@pytest.mark.parametrize("flag", ["true", "false", None, 0, 1, [], "missing"], ids=repr)
def test_admit_event_whose_private_flag_is_not_exactly_false_is_treated_as_private(flag: object) -> None:
    row = {**PRIVATE_EVENT, "private": flag}
    if flag == "missing":
        del row["private"]

    [event] = _events(row)

    assert (event["private"], event["title"], event["location"]) == (True, None, None)


def test_admit_open_event_is_unchanged() -> None:
    assert _events(EVENT) == [EVENT]


@pytest.mark.parametrize(
    "broken",
    [
        {"event_id": "Fertility clinic at nine"},
        {"event_id": None},
        {"day": "Fertility clinic"},
        {"start": {"note": "Fertility clinic"}},
        {"end": "10:00 Fertility clinic"},
        {"response": "Fertility clinic"},
        {"status": ["Fertility clinic"]},
    ],
    ids=lambda broken: next(iter(broken)),
)
def test_admit_private_event_with_text_where_a_flag_or_time_belongs_is_withheld(broken: Row) -> None:
    assert _events({**PRIVATE_EVENT, **broken}) == []


@pytest.mark.parametrize("row", [None, "Fertility clinic", 7, ["Fertility clinic"]], ids=repr)
def test_admit_event_that_is_not_an_object_is_withheld(row: object) -> None:
    assert _events(row) == []


@pytest.mark.parametrize("rows", [None, "Fertility clinic", {"a": "Fertility clinic"}], ids=repr)
def test_admit_calendar_whose_events_are_not_a_list_has_none(rows: object) -> None:
    body = admit(CALENDAR, {"events": rows}, Register(), OWN_ADDRESS)

    assert body == {"events": []}


def test_admit_calendar_keeps_only_the_window_beside_its_events() -> None:
    window = {"employee_id": "E-1", "from": "2031-03-03", "to": "2031-03-09"}

    body = admit(CALENDAR, {**window, "hint": "Fertility clinic", "events": []}, Register(), OWN_ADDRESS)

    assert body == {**window, "events": []}
