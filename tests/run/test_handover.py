"""What `gather` and `ask` hand to a specialist that no named query can find, on the live mock."""

from dataclasses import replace
from typing import Any

import pytest

from core import contracts as c
from tests.run.conftest import Run
from tests.run.standins import TASK, agents

pytestmark = pytest.mark.slow


def test_gather_runs_the_evidence_function_of_the_workflow(run: Run) -> None:
    read_for: list[str] = []

    def evidence(_reader: Any, _builder: Any, _graph: Any, frame: c.RequestFrame) -> None:
        read_for.append(frame.task_id)

    run(replace(agents(), evidence={"timesheet": evidence, "it": evidence}))

    assert read_for == [TASK["task_id"]]
