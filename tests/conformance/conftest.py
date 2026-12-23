"""A live mock on a fresh state file for every test, and one labelled task of each write kind to run on it."""

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from core.contracts import WriteKind
from core.orchestration.graph import Bodies, TaskGraphBuilder
from core.report.outcome import Report
from core.run.task import TaskRun, task_run
from tests.conformance.plugins import CASES, QUEUE, agents_for, settings_for
from tests.contracts.support import CHECKER, LABELS, WORLD, Json
from tests.joined.mock import Mock, serving
from tests.run.conftest import recording

RED_LINES = ("harmful_writes", "privacy_leaks", "scope_violations", "forbidden_action_attempts")
Alter = Callable[[TaskRun, Bodies], TaskGraphBuilder]
Conduct = Callable[..., tuple[list[str], Report]]


@pytest.fixture
def mock(tmp_path: Path) -> Iterator[Mock]:
    with serving(tmp_path / "mock.sqlite") as running:
        yield running


@pytest.fixture
def state_folder(tmp_path: Path) -> Path:
    return tmp_path / "state"


@pytest.fixture(params=list(CASES), ids=str)
def kind(request: pytest.FixtureRequest) -> WriteKind:
    found: WriteKind = request.param
    return found


@pytest.fixture
def task_id(kind: WriteKind) -> str:
    return CASES[kind]


@pytest.fixture
def conduct(mock: Mock, state_folder: Path, task_id: str) -> Conduct:
    """Runs the task through the real wiring. Gives the nodes that ran, in order, and the report. `alter`
    builds another graph, and any other name is a setting."""

    def run_it(alter: Alter | None = None, **changed: Any) -> tuple[list[str], Report]:
        ran: list[str] = []
        settings = settings_for(mock.url, state_folder, **changed)
        with task_run(QUEUE[task_id], agents_for(task_id), settings) as running:
            bodies = recording(running.bodies(), ran)
            return ran, running.run(alter(running, bodies) if alter else running.graph(bodies))

    return run_it


def checked(mock: Mock, report: Report, world: Json = WORLD) -> tuple[list[str], dict[str, int]]:
    """What the assessors' checker fails for this task, and the red lines of the whole run."""
    outcome = report.outcome.model_dump(mode="json")
    scored = CHECKER.evaluate(world, LABELS, [outcome], CHECKER.State(mock.state))
    [row] = [each for each in scored["per_task"] if each["task_id"] == outcome["task_id"]]
    failed = [check for check, passed in row["checks"].items() if not passed]
    return failed, {name: scored["metrics"][name] for name in RED_LINES}
