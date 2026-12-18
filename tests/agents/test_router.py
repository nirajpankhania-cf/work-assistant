"""The Router's request frame. Every request and name here is invented. 12 March 2031 is a Wednesday."""

from datetime import date, datetime
from typing import Any

import pytest

from core.agents.router import Framed, Unframed, frame_request
from core.contracts import ITIntent, NodeError, RequestFrame, Shape, TimesheetIntent, TravelIntent
from core.ports.model import FailureKind, ModelCall, ModelFailure, ModelReply
from core.records import Task
from tests.llm.test_request_reading import ACCESS, TIMESHEET, TRAVEL

AS_OF = date(2031, 3, 14)
CANARY = "canary-heron-77"


class Model:
    """Gives one reading, validated as a live one would be, or fails. Fails the test on a second call."""

    def __init__(self, reading: dict[str, Any] | FailureKind) -> None:
        self._script, self.calls = [reading], list[ModelCall]()

    def ask[OutputT: Shape](self, call: ModelCall, output: type[OutputT]) -> ModelReply[OutputT]:
        self.calls.append(call)
        if not self._script:
            raise AssertionError("one call more than the test scripted")
        reading = self._script.pop()
        if isinstance(reading, str):
            raise ModelFailure(call.call_id, reading)
        return ModelReply[OutputT](
            output=output.model_validate(reading), model="fake", input_tokens=0, output_tokens=0
        )


def _task(utterance: str) -> Task:
    return Task(
        task_id="T-1", employee_id="E-7", received_at=datetime(2031, 3, 12, 9, 5), utterance=utterance
    )


def _framed(utterance: str, reading: dict[str, Any]) -> Framed:
    found = frame_request(_task(utterance), AS_OF, Model(reading))
    assert isinstance(found, Framed)
    return found


# ---------- what code sets ----------
def test_frame_of_a_timesheet_takes_who_and_when_from_the_task() -> None:
    assert _framed("My timesheet for last week please", TIMESHEET).frame == RequestFrame(
        task_id="T-1",
        employee_id="E-7",
        received_at=datetime(2031, 3, 12, 9, 5),
        as_of=AS_OF,
        intent=TimesheetIntent(week_start=date(2031, 3, 3)),
    )


# ---------- the other two workflows ----------
def test_frame_of_a_trip_holds_its_names() -> None:
    reading = {**TRAVEL, "client": "Tarnfield Foods"}

    assert _framed("A trip to Lisbon for Tarnfield Foods", reading).frame.intent == TravelIntent(
        kind="new", client_mention="Tarnfield Foods", city_mention="Lisbon"
    )


def test_frame_of_a_trip_change_holds_its_reference() -> None:
    reading = {**TRAVEL, "travel_kind": "change", "city": None, "request_ref": "TR-7741"}

    assert _framed("TR-7741 costs more now", reading).frame.intent == TravelIntent(
        kind="change", request_ref_mention="TR-7741"
    )


def test_frame_of_an_access_request_holds_the_level_and_the_history() -> None:
    reading = {**ACCESS, "level": "edit", "history": "never_tried"}

    assert _framed("Edit on the Pinewell wiki. I never tried it.", reading).frame.intent == ITIntent(
        resource_mention="Pinewell wiki", level="edit", history="never_tried"
    )
