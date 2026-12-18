"""The airlock: what a body may still hold when it leaves the gateway (ARCHITECTURE.md §5.3, §5.4)."""

from typing import Any

from core.gateway.airlock import Register, admit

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
