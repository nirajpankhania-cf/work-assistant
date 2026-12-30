"""The wording of a question is kept beside its answer, so that a finished run can be shown.

Fast: the service is a function in this process. Every name here is invented.
"""

import json
from collections.abc import Iterator
from contextlib import closing
from functools import partial
from pathlib import Path

import httpx
import pytest

from core import contracts as c
from core.gateway.client import TaskGateway
from core.graph.sqlite_store import SqliteGraphStore, saved_graph
from core.orchestration.handover import answer_pointer
from core.orchestration.state import TaskState
from core.ports.graph_store import Node
from core.run.task import GRAPH_FILE, Settings, TaskRun, task_run
from tests.run.conftest import NOW
from tests.run.standins import ON, agents
from tests.run.test_restart import ASKING, EMPLOYEE, FRAME, QUEUED, TASK, Service

ABOUT = c.About(type="task", id=TASK)
NEED = c.QuestionNeed(
    about=ABOUT, reason="charge_code", field=None, template_vars=(("projects", "Harbour Survey, Tide Study"),)
)
NOTHING = c.TimesheetFacts(week_start=None, entries=(), confirmed_minutes=0, open_items=())


@pytest.fixture
def service() -> Service:
    return Service()


@pytest.fixture
def asking(tmp_path: Path, service: Service) -> Iterator[TaskRun]:
    """A task that has read its records and has one question to ask."""
    frame = agents().frame({**QUEUED})
    proposal = c.Proposal[c.TimesheetFacts, c.TimesheetDraft](facts=NOTHING, needs=(NEED,))
    with closing(SqliteGraphStore(tmp_path / GRAPH_FILE)) as store:
        graph = store.task(TASK, EMPLOYEE)
        graph.put_node(Node(id=FRAME, type="RequestFrame", props=frame.model_dump(mode="json")))
        graph.put_node(Node(id=ASKING, type="Proposal", props=proposal.model_dump(mode="json")))
    connect = partial(TaskGateway, transport=httpx.MockTransport(service))
    settings = Settings(
        "http://service.test", tmp_path, ON, True, lambda: NOW, lambda _: None, connect=connect
    )
    with task_run(QUEUED, agents(), settings) as running:
        yield running


def _ask(running: TaskRun) -> None:
    running.bodies().ask(
        TaskState(
            task_id=TASK,
            employee_id=EMPLOYEE,
            run_attempt=1,
            workflow="timesheet",
            frame_id=FRAME,
            proposal_id=ASKING,
            need_ids=(ABOUT.key,),
        )
    )


def _pointer(folder: Path) -> Node:
    [found] = [n for n in saved_graph(folder / GRAPH_FILE, TASK)[0] if n.id == answer_pointer(ABOUT)]
    return found


def test_ask_saves_the_exact_question_the_employee_was_asked(
    asking: TaskRun, service: Service, tmp_path: Path
) -> None:
    _ask(asking)

    [sent] = [json.loads(body) for body in service.posted]
    assert _pointer(tmp_path).props == {"answer_id": "ANS-9", "question": sent["question"]}


def test_ask_run_again_after_the_answer_was_kept_does_not_lose_the_question(
    asking: TaskRun, tmp_path: Path
) -> None:
    _ask(asking)
    before = _pointer(tmp_path)

    _ask(asking)

    assert _pointer(tmp_path) == before
