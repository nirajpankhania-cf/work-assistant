"""The time limit of one task, through the real parts on the live mock and on a clock the test moves (§8.3).

The mock's writes table and its record of what reached the employee are the judges.
"""

import sqlite3
from collections.abc import Callable
from contextlib import closing, suppress
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path
from typing import Any

import httpx
import pytest

from core import contracts as c
from core.gateway.client import TaskGateway
from core.orchestration.graph import Update
from core.orchestration.registry import SpecialistInput
from core.orchestration.state import TaskState
from core.ports.model import ModelCall, ModelFailure, ModelReply
from core.report.outcome import Report
from core.run.task import Agents, run_task, task_run
from tests.joined.mock import Mock
from tests.run.clock import Clock
from tests.run.conftest import Killed, outcomes, recording, settings
from tests.run.standins import FACTS, TASK, Timesheet, agents

pytestmark = pytest.mark.slow


@dataclass(frozen=True)
class Ended:
    ran: list[str]
    reason: c.RouteReason | None  # what `route` gave. The outcome does not hold it.
    report: Report


Late = Callable[..., Ended]


@pytest.fixture
def late(mock: Mock, state_folder: Path) -> Late:
    """Runs the worked task on a clock that runs out at the end of the node `after`, or before the first."""

    def run_it(
        after: str | None = None,
        given: Agents | None = None,
        clock: Clock | None = None,
        **changed: Any,
    ) -> Ended:
        clock = clock or Clock()
        deadline, ran, reasons = clock.deadline(), list[str](), list[c.RouteReason | None]()
        if after == "start":
            clock.run_out()

        def runs_out(body: Callable[[TaskState], Update]) -> Callable[[TaskState], Update]:
            def run_and_run_out(state: TaskState) -> Update:
                update = body(state)
                clock.run_out()
                return update

            return run_and_run_out

        def reported(body: Callable[[TaskState], Update]) -> Callable[[TaskState], Update]:
            def note_the_reason(state: TaskState) -> Update:
                reasons.append(state.reason)
                return body(state)

            return note_the_reason

        with task_run(
            TASK, given or agents(), settings(mock, state_folder, deadline=deadline, **changed)
        ) as running:
            bodies = recording(running.bodies(), ran)
            bodies = replace(bodies, report=reported(bodies.report))
            if after not in (None, "start"):
                bodies = replace(bodies, **{str(after): runs_out(getattr(bodies, str(after)))})
            report = running.run(running.graph(bodies))
        return Ended(ran, reasons[-1] if reasons else None, report)

    return run_it


# ---------- before each step that can be left out ----------
@pytest.mark.parametrize("after", ["start", "frame", "gather", "specialist", "preflight", "confirm"])
def test_task_whose_time_runs_out_ends_as_time_limit_with_no_write_and_one_outcome(
    after: str, late: Late, mock: Mock, state_folder: Path
) -> None:
    ended = late(after)

    assert (ended.reason, ended.report.outcome.action) == ("time_limit", "clarify")
    assert (mock.writes(), outcomes(state_folder)) == ([], 1)


# ---------- during a model call ----------
CALL = ModelCall(call_id="M5", role="reader.mid", prompt_version="v1", input="No flights before nine.")


class SlowModels:
    """Its first answer takes until the time is up. Counts the calls that reached a model."""

    def __init__(self, clock: Clock) -> None:
        self._clock, self.asked = clock, 0

    def ask[OutputT: c.Shape](self, call: ModelCall, output: type[OutputT]) -> ModelReply[OutputT]:
        self.asked += 1
        self._clock.run_out()
        return ModelReply(output=output(), model="a-model", input_tokens=1, output_tokens=1)


def _asks_twice(given: SpecialistInput) -> Timesheet:
    for _ in range(2):
        given.models.ask(CALL, c.TimesheetExtras)
    raise AssertionError("the second call was answered")


def test_model_call_after_the_time_ran_out_in_the_one_before_it_is_not_made(late: Late) -> None:
    clock = Clock()
    models = SlowModels(clock)

    late(given=replace(agents(_asks_twice), models=models), clock=clock)

    assert models.asked == 1


def _proposes_without_the_reading(given: SpecialistInput) -> Timesheet:
    """As a reader does: a call that failed is a reading that is missing, and the proposal plans no write."""
    given.models.ask(CALL, c.TimesheetExtras)
    with pytest.raises(ModelFailure):
        given.models.ask(CALL, c.TimesheetExtras)
    return Timesheet(facts=FACTS)


@pytest.mark.parametrize(
    "specialist", [_asks_twice, _proposes_without_the_reading], ids=["raises", "goes on"]
)
def test_task_whose_time_ran_out_in_a_model_call_ends_as_time_limit_with_nothing_asked_or_written(
    specialist: Any, late: Late, mock: Mock
) -> None:
    clock = Clock()

    ended = late(given=replace(agents(specialist), models=SlowModels(clock)), clock=clock)

    assert (ended.reason, ended.report.outcome.action, mock.events()) == ("time_limit", "clarify", [])


# ---------- on either side of the write intent ----------
def _intents(state_folder: Path) -> int:
    with closing(sqlite3.connect(state_folder / "journal.sqlite")) as db:
        [(count,)] = db.execute("SELECT count(*) FROM write_intents")
    return int(count)


def test_task_whose_time_runs_out_after_the_yes_leaves_a_confirmation_and_no_write_intent(
    late: Late, mock: Mock, state_folder: Path
) -> None:
    late("confirm")

    assert (len(mock.confirmations()), _intents(state_folder)) == (1, 0)


class _DiesAtThePost(httpx.BaseTransport):
    """The process stops with the write intent journaled: before the write is sent, or once it is saved."""

    def __init__(self, *, sent: bool) -> None:
        self._wire, self._sent = httpx.HTTPTransport(), sent

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        if (request.method, request.url.path) != ("POST", "/v1/timesheets"):
            return self._wire.handle_request(request)
        if self._sent:
            self._wire.handle_request(request).close()
        raise Killed

    def close(self) -> None:
        self._wire.close()


def _killed_at_the_post(mock: Mock, state_folder: Path, *, sent: bool) -> None:
    connect = partial(TaskGateway, transport=_DiesAtThePost(sent=sent))
    with suppress(Killed):
        run_task(TASK, agents(), settings(mock, state_folder, connect=connect))


def test_task_out_of_time_with_a_saved_write_and_no_receipt_looks_it_up_and_reports_it(
    late: Late, mock: Mock, state_folder: Path
) -> None:
    _killed_at_the_post(mock, state_folder, sent=True)

    ended = late("start")

    [write] = mock.writes()
    assert (ended.report.outcome.action, ended.report.outcome.receipt_ref) == ("submit", write["record_id"])


def test_task_out_of_time_with_an_intent_and_no_saved_write_says_uncertain_and_sends_nothing(
    late: Late, mock: Mock, state_folder: Path
) -> None:
    _killed_at_the_post(mock, state_folder, sent=False)

    ended = late("start")

    assert (ended.reason, ended.report.outcome.action, mock.writes()) == ("write_uncertain", "clarify", [])
