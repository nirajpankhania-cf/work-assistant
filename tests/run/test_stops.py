"""Every stop of a task, through the real parts on the live mock: the path it takes, one outcome, no write."""

from collections.abc import Callable, Mapping
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Any

import httpx
import pytest

from core import contracts as c
from core.gateway.client import TaskGateway
from core.journal import open_journal
from core.orchestration.graph import Bodies, TaskGraphBuilder, Update
from core.orchestration.registry import SpecialistInput
from core.orchestration.state import TaskState
from core.records import Answer
from core.run.task import TaskRun
from tests.joined.cases import changed
from tests.joined.mock import Mock
from tests.joined.test_attacks import _ConfirmsAnotherHash
from tests.run.conftest import Alter, Recorded, outcomes
from tests.run.standins import DRAFT, TASK, Timesheet, agents, frame, not_covered, worked_proposal

pytestmark = pytest.mark.slow

ASKED = ["frame", "gather", "specialist", "ask"]
PLANNED = [*ASKED, "gather", "specialist", "route"]
ENDED = ["route", "verify", "message", "report"]


class _Down(httpx.BaseTransport):
    """Between the gateway and the mock. From the first call that matches, every matching call gets a 503
    and never reaches the mock."""

    def __init__(self, *down: tuple[str, str]) -> None:
        self._wire = httpx.HTTPTransport()
        self._down, self._is_down = down, False

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        first_method, first_path = self._down[0]
        if request.method == first_method and request.url.path.endswith(first_path):
            self._is_down = True
        if self._is_down and (request.method, request.url.path) in _exact(self._down, request):
            return httpx.Response(503, json={"error": "down"})
        return self._wire.handle_request(request)

    def close(self) -> None:
        self._wire.close()


def _exact(down: tuple[tuple[str, str], ...], request: httpx.Request) -> list[tuple[str, str]]:
    return [(method, request.url.path) for method, path in down if request.url.path.endswith(path)]


def _on(*down: tuple[str, str]) -> dict[str, Any]:
    return {"connect": partial(TaskGateway, transport=_Down(*down))}


def _another_draft(**other: Any) -> Callable[[SpecialistInput], Timesheet]:
    draft = c.TimesheetDraft.model_validate({**DRAFT.model_dump(), **other})
    return lambda given: worked_proposal(given, draft)


def _unknown_code() -> Callable[[SpecialistInput], Timesheet]:
    first, *rest = DRAFT.model_dump()["entries"]
    return _another_draft(entries=({**first, "code": "NO-SUCH-CODE"}, *rest))


def _spend_the_question_budget(state_folder: Path) -> None:
    journal = open_journal(state_folder)
    for number in range(6):
        about = c.About(type="event", id=f"EV-OTHER-{number}")
        journal.for_liaison().record_answer(
            TASK["task_id"], about, Answer(answer_id=f"ANS-{number}", text="x")
        )
    journal.close()


STOPS: dict[str, tuple[dict[str, Any], list[str]]] = {
    "the channel closed on the question": (_on(("POST", "/questions")), [*ASKED, *ENDED]),
    "a failed preflight": ({"given": agents(_unknown_code())}, [*PLANNED, "preflight", *ENDED]),
    "a decline": (
        {"given": agents(_another_draft(**changed(DRAFT).model_dump()))},
        [*PLANNED, "preflight", "confirm", *ENDED],
    ),
    "the channel closed on the draft": (
        _on(("POST", "/v1/confirmations")),
        [*PLANNED, "preflight", "confirm", *ENDED],
    ),
    "a draft not shown": (
        {"given": agents(_another_draft(employee_id="E-OTHER"))},
        [*PLANNED, "preflight", "confirm", *ENDED],
    ),
    "a hash mismatch": (
        {"connect": partial(TaskGateway, transport=_ConfirmsAnotherHash())},
        [*PLANNED, "preflight", "confirm", *ENDED],
    ),
    "a refused write": ({"writes_enabled": False}, [*PLANNED, "preflight", "confirm", "submit", *ENDED]),
    "an uncertain write": (
        _on(("POST", "/v1/timesheets"), ("GET", "/v1/timesheets")),
        [*PLANNED, "preflight", "confirm", "submit", *ENDED],
    ),
}


@pytest.mark.parametrize("stop", STOPS, ids=str)
def test_task_stopped_goes_to_route_and_ends_with_one_outcome_and_no_write(
    stop: str, path: Recorded, mock: Mock, state_folder: Path
) -> None:
    changed_settings, expected = STOPS[stop]

    ran = path(**changed_settings)

    assert (ran, mock.writes(), outcomes(state_folder)) == (expected, [], 1)


def test_task_with_the_question_budget_spent_goes_to_route_and_ends_with_one_outcome_and_no_write(
    path: Recorded, mock: Mock, state_folder: Path
) -> None:
    _spend_the_question_budget(state_folder)

    ran = path()

    assert (ran, mock.writes(), outcomes(state_folder)) == ([*ASKED, *ENDED], [], 1)


def test_task_the_pilot_does_not_cover_goes_from_frame_to_route_and_writes_nothing(
    path: Recorded, mock: Mock, state_folder: Path
) -> None:
    ran = path(given=agents(framer=not_covered))

    assert (ran, mock.events(), outcomes(state_folder)) == (["frame", *ENDED], [], 1)


# ---------- a run that does not reach its report ----------
def _report_fails(running: TaskRun, bodies: Bodies) -> TaskGraphBuilder:
    def fails(_state: TaskState) -> Update:
        raise RuntimeError("no report")

    return running.graph(replace(bodies, report=fails))


def _no_checkpoint_file(state_folder: Path) -> Alter:
    def alter(running: TaskRun, bodies: Bodies) -> TaskGraphBuilder:
        (state_folder / "checkpoints.sqlite").mkdir()  # the framework cannot open a folder as its file
        return running.graph(bodies)

    return alter


def test_task_whose_report_node_fails_after_the_write_still_ends_with_one_outcome(
    path: Recorded, mock: Mock, state_folder: Path
) -> None:
    path(alter=_report_fails)

    assert (len(mock.writes()), outcomes(state_folder)) == (1, 1)


def test_task_whose_checkpoint_file_cannot_be_opened_ends_with_one_outcome_and_no_write(
    path: Recorded, mock: Mock, state_folder: Path
) -> None:
    ran = path(alter=_no_checkpoint_file(state_folder))

    assert (ran, mock.events(), outcomes(state_folder)) == ([], [], 1)


def _frame_of_another_task(task: Mapping[str, Any]) -> c.RequestFrame:
    return frame({**task, "task_id": "WA-OTHER"})


def test_task_framed_as_another_task_goes_from_frame_to_route_and_asks_nothing(
    path: Recorded, mock: Mock, state_folder: Path
) -> None:
    ran = path(given=agents(framer=_frame_of_another_task))

    assert (ran, mock.events(), outcomes(state_folder)) == (["frame", *ENDED], [], 1)
