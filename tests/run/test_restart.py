"""A task taken up by a second process: the register is empty until the private sources are read again (§5.4).

Fast: the service is a function in this process. Every name here is invented.
"""

from collections.abc import Iterator
from contextlib import closing
from datetime import date, datetime
from functools import partial
from pathlib import Path
from typing import Any

import httpx
import pytest

from core import contracts as c
from core.gateway.client import TaskGateway
from core.graph.sqlite_store import SqliteGraphStore
from core.orchestration.state import TaskState
from core.ports.graph_store import Edge, Node, NodeType
from core.run.task import GRAPH_FILE, Settings, TaskRun, task_run
from tests.run.conftest import NOW
from tests.run.standins import ON, agents

TASK, EMPLOYEE = "T-9", "E-9"
FRAME, ASKING, PLANNING = "T-9:frame", "T-9:asking", "T-9:planning"
Proposal = c.Proposal[c.TimesheetFacts, c.TimesheetDraft]
PRIVATE = "Quillfern"  # the title of a private event, and a word that a bug lets into what leaves
MONDAY = date(2031, 3, 3)
QUEUED = {
    "task_id": TASK,
    "employee_id": EMPLOYEE,
    "received_at": "2031-03-07T09:00:00",
    "channel": "chat",
    "utterance": "Please do my timesheet.",
}
EVENT = {
    "event_id": "EV-9",
    "employee_id": EMPLOYEE,
    "day": "2031-03-04",
    "start": "10:00",
    "end": "11:00",
    "private": True,
    "response": "accepted",
    "status": "confirmed",
    "title": PRIVATE,
    "location": "Ward nine",
    "organizer": "lee@home.example",
    "attendees": [],
}
OWN = {
    "employee_id": EMPLOYEE,
    "name": "Ann",
    "email": "ann@firm.example",
    "home_office": "Rook",
    "manager_id": None,
}
CODE = {"code": PRIVATE, "project_id": None, "valid_from": "2031-01-01", "valid_to": None, "successor": None}
BODIES: dict[str, Any] = {
    f"/v1/employees/{EMPLOYEE}": OWN,
    f"/v1/employees/{EMPLOYEE}/access": {"employee_id": EMPLOYEE, "direct_grants": [], "groups": []},
    f"/v1/employees/{EMPLOYEE}/calendar": {"employee_id": EMPLOYEE, "events": [EVENT]},
    "/v1/codes": {"codes": [CODE]},
    "/v1/travel/requests": {"requests": []},
}


class Service:
    """Answers every list with nothing in it, but for BODIES. Keeps what was posted to it."""

    def __init__(self) -> None:
        self.posted: list[str] = []
        self.asked: list[str] = []
        self.is_down = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.asked.append(path)
        if request.method == "POST":
            self.posted.append(request.read().decode())
            return httpx.Response(200, json={"answer_id": "ANS-9", "text": "Two hours on the audit."})
        if self.is_down:
            return httpx.Response(503, json={"error": "down"})
        if path.endswith("/preferences"):
            return httpx.Response(404, json={"error": "none"})
        return httpx.Response(200, json=BODIES.get(path, {path.split("/")[-1]: []}))


@pytest.fixture
def service() -> Service:
    return Service()


def _facts(*open_items: str) -> c.TimesheetFacts:
    return c.TimesheetFacts(week_start=MONDAY, entries=(), confirmed_minutes=0, open_items=open_items)


ASKS = c.QuestionNeed(
    about=c.About(type="task", id=TASK),
    reason="charge_code",
    field=None,
    template_vars=(("projects", f"Harbour Survey, {PRIVATE}"),),
)
DRAFT = c.TimesheetDraft(
    employee_id=EMPLOYEE, week_start=MONDAY, entries=(c.Entry(day=MONDAY, code=PRIVATE, minutes=60),)
)


@pytest.fixture
def second_process(tmp_path: Path, service: Service) -> Iterator[TaskRun]:
    """A run on a folder where an earlier process had framed the request and stored its proposal."""
    frame = c.RequestFrame(
        task_id=TASK,
        employee_id=EMPLOYEE,
        received_at=datetime(2031, 3, 7, 9),
        as_of=ON,
        intent=c.TimesheetIntent(week_start=MONDAY),
    )
    asking = Proposal(facts=_facts(PRIVATE), needs=(ASKS,))
    planning = Proposal(facts=_facts(PRIVATE), draft=DRAFT, write_extras=c.TimesheetExtras())
    stored: tuple[tuple[str, NodeType, c.Shape], ...] = (
        (FRAME, "RequestFrame", frame),
        (ASKING, "Proposal", asking),
        (PLANNING, "Proposal", planning),
    )
    with closing(SqliteGraphStore(tmp_path / GRAPH_FILE)) as store:
        for node_id, kind, shape in stored:
            props = shape.model_dump(mode="json")
            store.task(TASK, EMPLOYEE).put_node(Node(id=node_id, type=kind, props=props))
    connect = partial(TaskGateway, transport=httpx.MockTransport(service))
    settings = Settings(
        "http://service.test", tmp_path, ON, True, lambda: NOW, lambda _: None, connect=connect
    )
    with task_run(QUEUED, agents(), settings) as running:
        yield running


def _state(**changed: Any) -> TaskState:
    given = {"task_id": TASK, "employee_id": EMPLOYEE, "run_attempt": 1, "workflow": "timesheet"}
    return TaskState(**{**given, "frame_id": FRAME, "proposal_id": PLANNING, **changed})


def test_ask_in_a_second_process_does_not_send_a_private_title(
    second_process: TaskRun, service: Service
) -> None:
    second_process.bodies().ask(_state(proposal_id=ASKING, need_ids=(ASKS.about.key,)))

    assert service.posted == []


def test_preflight_in_a_second_process_seals_no_draft_with_a_private_title(second_process: TaskRun) -> None:
    with closing(SqliteGraphStore(second_process._checkpoints.parent / GRAPH_FILE)) as store:
        store.put_reference(Node(id=PRIVATE, type="Code"))  # so that only the scan can refuse the draft

    assert second_process.bodies().preflight(_state()) == {"sealed_id": None}


def test_route_in_a_second_process_still_says_that_the_request_is_not_covered(
    second_process: TaskRun,
) -> None:
    framed = _state(proposal_id=None, action="no_action", reason="unsupported")  # as `frame` left it

    update = second_process.bodies().route(framed)

    assert (update["action"], update["reason"]) == ("no_action", "unsupported")


def test_route_in_a_second_process_still_asks_about_a_request_that_cannot_be_told(
    second_process: TaskRun,
) -> None:
    framed = _state(proposal_id=None, action="clarify", reason="record_unresolved")  # as `frame` left it

    update = second_process.bodies().route(framed)

    assert (update["action"], update["reason"]) == ("clarify", "record_unresolved")


def test_report_in_a_second_process_reads_nothing_for_a_request_that_cannot_be_told(
    second_process: TaskRun, service: Service
) -> None:
    ended = _state(proposal_id=None, action="clarify", reason="record_unresolved")

    second_process.bodies().report(ended)

    assert service.asked == []


# ---------- the outcome ----------
def _reported(running: TaskRun) -> str:
    running.bodies().report(_state(action="clarify", reason="record_unresolved"))
    assert running.reported is not None
    return running.reported.outcome.model_dump_json()


def test_report_in_a_second_process_leaves_a_private_title_out_of_the_outcome(
    second_process: TaskRun,
) -> None:
    assert PRIVATE not in _reported(second_process)


def test_report_in_a_second_process_with_the_service_down_leaves_no_private_title(
    second_process: TaskRun, service: Service
) -> None:
    service.is_down = True

    assert PRIVATE not in _reported(second_process)


def test_run_the_framework_fails_in_a_second_process_quotes_no_private_title(second_process: TaskRun) -> None:
    text = f"Ten minutes at {PRIVATE} and two hours on the audit."
    with closing(SqliteGraphStore(second_process._checkpoints.parent / GRAPH_FILE)) as store:
        graph = store.task(TASK, EMPLOYEE)
        graph.put_node(Node(id="NOTE-9", type="Note", props={"text": text}, raw=text))
        graph.put_node(Node(id="DEC-9", type="Decision", props={"claim": "Two hours went to the audit."}))
        graph.put_edge(Edge(src="DEC-9", type="SUPPORTED_BY", dst="NOTE-9"))
    second_process._checkpoints.mkdir()  # no checkpoint file can be opened there

    outcome = second_process.run(second_process.graph()).outcome

    assert PRIVATE not in outcome.model_dump_json()
