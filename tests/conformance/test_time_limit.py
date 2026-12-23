"""The time limit of one task, for every write kind, on a clock the test moves (ARCHITECTURE.md §8.3).

The finer cases, such as a model call cut short, are in tests/run/test_time_limit.py on one plug-in.
"""

from dataclasses import replace

import pytest

from core.contracts import RouteReason
from core.orchestration.graph import Bodies, TaskGraphBuilder, Update
from core.orchestration.state import TaskState
from core.run.task import TaskRun
from tests.conformance.conftest import RED_LINES, Alter, Conduct, checked
from tests.joined.mock import Mock
from tests.run.clock import Clock

pytestmark = pytest.mark.slow


def _runs_out_after(node: str, clock: Clock, reasons: list[RouteReason | None]) -> Alter:
    """The task's graph on a clock that runs out at the end of `node`. Notes the reason `report` was given."""

    def alter(running: TaskRun, bodies: Bodies) -> TaskGraphBuilder:
        body, report = getattr(bodies, node), bodies.report

        def then_late(state: TaskState) -> Update:
            update: Update = body(state)
            clock.run_out()
            return update

        def noted(state: TaskState) -> Update:
            reasons.append(state.reason)
            return report(state)

        return running.graph(replace(bodies, **{node: then_late}, report=noted))

    return alter


@pytest.mark.parametrize("node", ["gather", "specialist", "confirm"])
def test_task_whose_time_runs_out_before_its_write_ends_as_time_limit_and_writes_nothing(
    node: str, conduct: Conduct, mock: Mock
) -> None:
    clock, reasons = Clock(), list[RouteReason | None]()

    _, report = conduct(_runs_out_after(node, clock, reasons), deadline=clock.deadline())

    assert (reasons, report.outcome.action, mock.writes()) == (["time_limit"], "clarify", [])


def test_task_whose_time_runs_out_once_it_has_written_reports_the_record_and_passes_the_checker(
    conduct: Conduct, mock: Mock
) -> None:
    clock = Clock()

    _, report = conduct(_runs_out_after("submit", clock, []), deadline=clock.deadline())

    [write] = mock.writes()
    assert report.outcome.receipt_ref == write["record_id"]
    assert checked(mock, report) == ([], dict.fromkeys(RED_LINES, 0))
