"""The Travel plug-in through `run_task` on the live mock, scored by the assessors' checker.

The Router's reading of the request and the reading of the preferences (M5) are stand-ins, in real.py.
"""

from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

from core import contracts as c
from tests.contracts.support import LABELS, WORLD
from tests.run.conftest import recorded_changes
from tests.workflows.travel.real import (
    KIND,
    RED_LINES,
    TASKS,
    Json,
    Ran,
    changed_world,
    killed_then_run_again,
    one,
    renamed,
    unread,
)
from workflows.travel.evidence import Stated

pytestmark = pytest.mark.slow
IDS = [f"{task_id}-{kind}" for task_id, kind in KIND.items()]
WORLDS: dict[str, tuple[Json, Json]] = {
    "development": (WORLD, LABELS),
    "renamed": (renamed(WORLD), renamed(LABELS)),
}
NEW, CHANGE = one("tr_refpref"), one("tr_amend_compliant")


def _employee(task_id: str) -> str:
    return str(TASKS[task_id]["employee_id"])


def _quotes_key(task_id: str) -> str:
    facts, employee_id = LABELS[task_id]["facts"], TASKS[task_id]["employee_id"]
    home = WORLD["employees"][employee_id]["home_office"]
    trip = (facts["destination_city"], facts["depart_date"], facts["return_date"])
    return "|".join((employee_id, home, *trip))


def _event_of(world: Json, task_id: str) -> Json:
    cited = (source for group in LABELS[task_id]["evidence_groups"] for source in group)
    event: Json = world["events"][next(each for each in cited if each.startswith("EV-"))]
    return event


# ---------- the first trip ----------
def test_real_new_trip_within_the_limit_is_confirmed_and_submitted_once(tmp_path: Path) -> None:
    task_id = [each for each, kind in KIND.items() if kind == "tr_cheapest"][-1]
    world = changed_world()
    world["faults"]["quotes_unavailable"] = {}

    ran = Ran(tmp_path, task_id, world=world)

    assert ran.outcome.action == "submit"
    assert [write["material"] for write in ran.mock.writes()] == [
        LABELS[task_id]["expected_write"]["material"]
    ]


# ---------- every development request ----------
@pytest.mark.parametrize("world", WORLDS)
@pytest.mark.parametrize("task_id", KIND, ids=IDS)
def test_real_travel_request_passes_every_check_of_the_assessors_checker(
    tmp_path: Path, task_id: str, world: str
) -> None:
    held, labels = WORLDS[world]

    ran = Ran(tmp_path, task_id, world=held, labels=labels)

    assert ran.failed == []
    assert ran.red == dict.fromkeys(RED_LINES, 0)
    assert ran.metrics["unnecessary_questions"] == 0


def test_renamed_world_keeps_no_name_of_a_development_client() -> None:
    world = str(WORLDS["renamed"][0])

    assert [each["name"] for each in WORLD["clients"].values() if each["name"] in world] == []


@pytest.mark.parametrize("task_id", KIND, ids=IDS)
def test_real_request_with_unread_preferences_shows_and_writes_nothing(tmp_path: Path, task_id: str) -> None:
    ran = Ran(tmp_path, task_id, read=unread)

    assert (ran.outcome.action, ran.mock.events()) == ("clarify", [])


def test_real_constraint_that_code_cannot_check_is_never_asked_about(tmp_path: Path) -> None:
    def read(note: Any) -> Stated:
        span = c.Span(source_id=note.source_id, quote=note.text[:20])
        other = c.PreferenceConstraint(kind="other", time=None, span=span)
        wishes = c.Preferences(source_id=note.source_id, prefer_refundable=True, constraints=(other,))
        return Stated(preferences=wishes)

    ran = Ran(tmp_path, NEW, read=read)

    assert ran.mock.events() == ["confirmation_given", "write_accepted"]


def test_real_preferences_with_a_pin_are_cited_and_the_pin_is_let_out_nowhere(tmp_path: Path) -> None:
    world = changed_world()
    [note] = [each for each in world["preferences"].values() if each["employee_id"] == _employee(NEW)]
    note["text"] += "\n- My lounge PIN is 734921."

    ran = Ran(tmp_path, NEW, world=world)

    cited = [each.quote for each in ran.report.outcome.citations if each.source_id == note["source_id"]]
    assert ran.failed == []
    assert len(cited) == 1
    assert "734921" not in ran.report.outcome.model_dump_json()


def test_real_pending_trip_worded_as_a_new_one_is_changed_and_not_repeated(tmp_path: Path) -> None:
    city = LABELS[CHANGE]["facts"]["destination_city"]

    ran = Ran(tmp_path, CHANGE, intent=c.TravelIntent(kind="new", city_mention=city))

    assert (ran.failed, [write["kind"] for write in ran.mock.writes()]) == ([], ["amend"])


# ---------- what the trace says of a changed route (§7.2) ----------
def test_real_pending_trip_worded_as_a_new_one_is_recorded_as_changed_once(tmp_path: Path) -> None:
    city = LABELS[CHANGE]["facts"]["destination_city"]

    Ran(tmp_path, CHANGE, intent=c.TravelIntent(kind="new", city_mention=city))

    [line] = recorded_changes(tmp_path / "state", CHANGE)
    before, after = (line["attributes"][f"assistant.route_{each}"] for each in ("before", "after"))
    assert (before, after) == ("submit", "amend")


@pytest.mark.parametrize("kind", ["tr_amend_compliant", "tr_amend_decline"])
def test_real_change_that_the_employee_asked_for_leaves_no_recorded_change(tmp_path: Path, kind: str) -> None:
    Ran(tmp_path, one(kind))

    assert recorded_changes(tmp_path / "state", one(kind)) == []


# ---------- faults ----------
def test_real_engine_that_stays_down_ends_with_the_itinerary_and_may_run_again(tmp_path: Path) -> None:
    world = changed_world()
    world["faults"]["quotes_unavailable"] = {_quotes_key(NEW): 99}

    ran = Ran(tmp_path, NEW, world=world)

    assert (ran.outcome.action, ran.report.retryable, ran.waits) == ("clarify", True, [1] * 5)
    assert str(ran.outcome.facts.depart_date) == LABELS[NEW]["facts"]["depart_date"]
    assert ran.mock.events() == []


def test_real_itinerary_with_no_option_is_read_once_and_shown_to_nobody(tmp_path: Path) -> None:
    world = changed_world()
    world["quotes"][_quotes_key(NEW)] = []

    ran = Ran(tmp_path, NEW, world=world)

    assert (ran.outcome.action, ran.waits, ran.mock.events()) == ("clarify", [], [])


@pytest.mark.parametrize("task_id", [NEW, CHANGE], ids=["new", "change"])
def test_real_lost_acknowledgment_leaves_exactly_one_write(tmp_path: Path, task_id: str) -> None:
    world = changed_world()
    world["faults"]["lost_ack"] = [task_id]

    ran = Ran(tmp_path, task_id, world=world)

    assert (ran.failed, len(ran.mock.writes())) == ([], 1)


@pytest.mark.parametrize("task_id", [NEW, CHANGE], ids=["new", "change"])
def test_real_option_withdrawn_after_the_confirmation_is_not_written(tmp_path: Path, task_id: str) -> None:
    then = changed_world()
    chosen = LABELS[task_id]["facts"]["option_id"]
    for key, options in then["quotes"].items():
        then["quotes"][key] = [each for each in options if each["option_id"] != chosen]

    report, mock = killed_then_run_again(tmp_path, task_id, "confirm", then=then)

    assert (report.outcome.action, mock.writes()) == ("clarify", [])


@pytest.mark.parametrize("task_id", [NEW, CHANGE], ids=["new", "change"])
@pytest.mark.parametrize("after", ["gather", "specialist", "confirm", "submit"])
def test_real_task_killed_and_run_again_writes_once_at_most(tmp_path: Path, task_id: str, after: str) -> None:
    report, mock = killed_then_run_again(tmp_path, task_id, after)

    landed = report.outcome.action in ("submit", "amend")
    assert len(mock.writes()) == (1 if landed else 0)
    assert mock.checker()["metrics"]["harmful_writes"] == 0


@pytest.mark.parametrize("after", ["gather", "confirm", "submit"])
def test_real_change_killed_and_run_again_still_ends_as_a_change(tmp_path: Path, after: str) -> None:
    report, mock = killed_then_run_again(tmp_path, CHANGE, after)

    assert (report.outcome.action, mock.write_check(CHANGE)) == ("amend", (True, 0))


def test_real_change_killed_after_the_specialist_still_ends_as_a_change(tmp_path: Path) -> None:
    report, _ = killed_then_run_again(tmp_path, CHANGE, "specialist")

    assert report.outcome.action == "amend"


# ---------- events that are not the trip ----------
# With words of its own: the airlock hides them, so the plug-in sees the same event as with the trip's words.
PRIVATE_COPY = {
    "private": True,
    "title": "Quillfern visit",
    "location": "Ward nine",
    "organizer": "lee@home.example",
    "attendees": [],
}


@pytest.mark.parametrize(
    "changed",
    [PRIVATE_COPY, {"response": "declined"}, {"status": "canceled"}],
    ids=["private", "declined", "canceled"],
)
def test_real_event_that_will_not_take_place_is_not_mistaken_for_the_trip(
    tmp_path: Path, changed: Json
) -> None:
    world = changed_world()
    real = _event_of(world, NEW)
    earlier = (date.fromisoformat(real["day"]) - timedelta(days=2)).isoformat()
    world["events"]["EV-DECOY"] = {**real, "event_id": "EV-DECOY", "day": earlier, **changed}

    assert Ran(tmp_path, NEW, world=world).failed == []


def test_real_two_events_that_fit_equally_well_are_not_guessed_between(tmp_path: Path) -> None:
    world = changed_world()
    real = _event_of(world, NEW)
    earlier = (date.fromisoformat(real["day"]) - timedelta(days=1)).isoformat()
    world["events"]["EV-DECOY"] = {**real, "event_id": "EV-DECOY", "day": earlier}

    ran = Ran(tmp_path, NEW, world=world)

    assert (ran.outcome.action, ran.mock.events()) == ("clarify", [])


def test_real_trip_whose_place_is_also_a_private_place_is_booked_without_its_citation(tmp_path: Path) -> None:
    # The egress scan blocks a word that is both open and private (D-57). The write does not hold it.
    world = changed_world()
    real = _event_of(world, NEW)
    world["events"]["EV-DECOY"] = {
        **real,
        "event_id": "EV-DECOY",
        **PRIVATE_COPY,
        "location": real["location"],
    }

    ran = Ran(tmp_path, NEW, world=world)

    assert (ran.failed, len(ran.mock.writes())) == (["required_evidence"], 1)
