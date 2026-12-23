"""A task whose process dies between its receipt and its outcome, and that a second process then finishes.

The write landed and the journal says so. The second process never made it, so it has to read that.
"""

from collections.abc import Callable
from dataclasses import replace

import pytest

from core.orchestration.graph import Bodies, TaskGraphBuilder, Update
from core.orchestration.state import TaskState
from core.run.task import TaskRun
from tests.joined.mock import Mock
from tests.run.conftest import Recorded, Run


class Gone(BaseException):
    """The process dies here. Not an Exception, so no node can end the task because of it."""


def _dies_in(node: str, mock: Mock) -> Callable[[TaskRun, Bodies], TaskGraphBuilder]:
    def alter(running: TaskRun, bodies: Bodies) -> TaskGraphBuilder:
        body = getattr(bodies, node)

        def dies(state: TaskState) -> Update:
            if mock.writes():
                raise Gone
            update: Update = body(state)
            return update

        return running.graph(replace(bodies, **{node: dies}))

    return alter


@pytest.mark.parametrize("node", ["route", "verify", "message", "report"])
def test_run_task_killed_after_its_receipt_was_saved_reports_the_receipt(
    run: Run, path: Recorded, mock: Mock, node: str
) -> None:
    with pytest.raises(Gone):
        path(alter=_dies_in(node, mock))

    outcome = run().outcome

    [written] = mock.writes()
    assert (outcome.action, outcome.receipt_ref) == ("submit", written["record_id"])
