"""What `gather` and `ask` hand to a specialist that no named query can find, on the live mock."""

from dataclasses import replace
from typing import Any

import pytest

from core import contracts as c
from core.orchestration.handover import answer_pointer
from core.orchestration.registry import SpecialistInput
from tests.run.conftest import Run
from tests.run.standins import ANSWER_ID, HOLD_EVENT, TASK, agents, worked_proposal

pytestmark = pytest.mark.slow


def test_gather_runs_the_evidence_function_of_the_workflow(run: Run) -> None:
    read_for: list[str] = []

    def evidence(_reader: Any, _builder: Any, _graph: Any, frame: c.RequestFrame) -> None:
        read_for.append(frame.task_id)

    run(replace(agents(), evidence={"timesheet": evidence, "it": evidence}))

    assert read_for == [TASK["task_id"]]


def test_ask_leaves_the_answer_where_the_specialist_can_find_it(run: Run) -> None:
    found: list[object] = []

    def specialist(given: SpecialistInput) -> Any:
        proposal = worked_proposal(given)
        if not proposal.needs:
            pointer = given.graph.node(answer_pointer(c.About(type="event", id=HOLD_EVENT)))
            found.append(pointer.props["answer_id"])
        return proposal

    run(agents(specialist))

    assert found == [ANSWER_ID]
