"""The Travel rules on the 14 labelled development requests, as a held-out check.

The rules were written from AQ-TRAVEL-2026 alone, before this file was. Each request's inputs are
built by hand from the development records, as the Evidence agent and the specialist will build them:
the event and city that the label cites, the employee's preferences, and the fare engine's options for
the itinerary that the rules derive. The charge code (clause 7) and a pending request (clause 8) are not
rules over an option, so they are not compared. For an amendment, the options are the requote.
"""

import json
import re
from datetime import time
from typing import Any

import pytest

from core import contracts as c
from core import records as r
from tests.contracts.support import LABELS, WORLD
from workflows.travel import rules

POLICY = c.PolicyParams(
    limit_usd_by_tier=((1, 900), (2, 650), (3, 650)),
    same_day_departure_from=time(12),
    same_day_return_until=time(16),
    arrival_buffer_minutes=120,
    departure_buffer_minutes=90,
    service_desk_queue="Desk",
)
TASKS = {task["task_id"]: task for task in WORLD["tasks"]}
TRAVEL = sorted(task_id for task_id, label in LABELS.items() if label["workflow"] == "travel")
COMPARED = ("depart_date", "return_date", "option_id", "estimate_usd", "exception_required")


def _load[ShapeT: c.Shape](shape: type[ShapeT], record: Any) -> ShapeT:
    return shape.model_validate_json(json.dumps(record))


def _preferences(employee_id: str) -> c.Preferences:
    """Read by hand, as the Evidence reader would: refundability and any earliest departure."""
    note = next(p for p in WORLD["preferences"].values() if p["employee_id"] == employee_id)
    words = c.Span(source_id=note["source_id"], quote=note["text"][:40])
    limits = tuple(
        c.PreferenceConstraint(kind="earliest_departure", time=time(int(hour), int(minute)), span=words)
        for hour, minute in re.findall(r"departing before (\d\d):(\d\d)", note["text"])
    )
    refundable = "prefer refundable" in note["text"]
    return c.Preferences(source_id=note["source_id"], prefer_refundable=refundable, constraints=limits)


def _facts(task_id: str) -> dict[str, Any]:
    label, employee_id = LABELS[task_id], TASKS[task_id]["employee_id"]
    cited = {group[0] for group in label["evidence_groups"]}
    event = _load(r.CalendarEvent, next(WORLD["events"][i] for i in sorted(cited) if i.startswith("EV-")))
    city = _load(r.City, next(v for v in WORLD["cities"].values() if v["city_id"] in cited))
    home = WORLD["employees"][employee_id]["home_office"]
    trip = rules.itinerary(event, POLICY)
    request = label["facts"]["request_ref"]
    key = (
        f"requote:{request}"
        if request
        else f"{employee_id}|{home}|{city.city}|{trip.depart_date}|{trip.return_date}"
    )
    preferences = _preferences(employee_id)
    options = [_load(r.TravelOption, o) for o in WORLD["quotes"].get(key, [])]
    fitting = [o for o in options if rules.fits(o, trip, event, POLICY, preferences)]
    ceiling = rules.limit(city, POLICY)
    assert ceiling is not None
    choice = rules.choose(fitting, ceiling, preferences.prefer_refundable)
    return {
        "depart_date": trip.depart_date.isoformat(),
        "return_date": trip.return_date.isoformat(),
        "option_id": choice.option.option_id if choice else "",
        "estimate_usd": choice.estimate if choice else None,
        "exception_required": choice.exception if choice else False,
    }


def test_labelled_travel_requests_are_the_fourteen_development_ones() -> None:
    assert len(TRAVEL) == 14


@pytest.mark.parametrize("task_id", TRAVEL)
def test_rules_on_a_labelled_request_give_the_labelled_facts(task_id: str) -> None:
    expected = {key: LABELS[task_id]["facts"][key] for key in COMPARED}

    assert _facts(task_id) == expected
