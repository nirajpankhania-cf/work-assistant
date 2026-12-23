"""A task whose process dies in the short time between a node's result and the checkpoint after it.

The framework saves the two one after the other. A second process then finds a node that has a result, and no
node that waits to run. That is not a finished task, and starting it again from the request loses it.
"""

import sqlite3
from collections.abc import Callable
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest

from core.orchestration.graph import Bodies, TaskGraphBuilder, Update
from core.orchestration.state import TaskState
from core.run.task import CHECKPOINT_FILE, TaskRun
from tests.joined.mock import Mock
from tests.run.conftest import Recorded, Run

NODES = [
    "gather",
    "specialist",
    "ask",
    "route",
    "preflight",
    "confirm",
    "submit",
    "verify",
    "message",
    "report",
]


class Gone(BaseException):
    """The process dies here. Not an Exception, so no node can end the task because of it."""


def _dies_in(node: str) -> Callable[[TaskRun, Bodies], TaskGraphBuilder]:
    def dies(_state: TaskState) -> Update:
        raise Gone

    return lambda running, bodies: running.graph(replace(bodies, **{node: dies}))


def _lose_the_last_checkpoint(state_folder: Path) -> None:
    """Leaves the files as a kill between the two saves does: the result without the checkpoint."""
    with closing(sqlite3.connect(state_folder / CHECKPOINT_FILE)) as db, db:
        db.execute(
            "DELETE FROM checkpoints WHERE checkpoint_id = (SELECT max(checkpoint_id) FROM checkpoints)"
        )


@pytest.mark.parametrize("node", NODES)
def test_run_task_killed_before_the_checkpoint_of_a_finished_node_goes_on(
    run: Run, path: Recorded, mock: Mock, state_folder: Path, node: str
) -> None:
    with pytest.raises(Gone):
        path(alter=_dies_in(node))
    _lose_the_last_checkpoint(state_folder)

    outcome = run().outcome

    assert (outcome.action, len(mock.writes())) == ("submit", 1)
