"""The employee is told that a secret was cut, whichever way their request ends (ARCHITECTURE.md §5.4, §5.7).

Fast: the service is a function in this process. Every name and secret here is invented.
"""

from collections.abc import Callable, Mapping
from functools import partial
from pathlib import Path
from typing import Any

import httpx
import pytest

from core.contracts import Outcome
from core.gateway.client import TaskGateway, read_queue
from core.report.outcome import CUT_SECRET_NOTICE, LAST_RESORT_MESSAGE, nothing_done
from core.run.queue import Received
from core.run.task import Settings, run_task, task_run
from core.run.worker import RunStopped
from tests.run import standins
from tests.run.conftest import NOW
from tests.run.test_restart import EMPLOYEE, EVENT, QUEUED, Service
from tests.run.test_runner import EARLY, LATE, Worker, _down, _journal, _run, _save

SECRET = "Heron42lake"
TOLD = f"My password is {SECRET}."
ASKED_WITH_A_SECRET = {**QUEUED, "utterance": f"Please do my timesheet. {TOLD}"}
WITH_A_CUT = {**LATE, "utterance": "Book me a flight. My password is [withheld]."}


class Holding(Service):
    """The queue holds `task`. `bodies` gives the reply for a route by its last word."""

    def __init__(self, task: Received, bodies: Mapping[str, Any]) -> None:
        super().__init__()
        self._bodies: dict[str, Any] = {"tasks": {"tasks": [task]}, **bodies}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = self._bodies.get(request.url.path.split("/")[-1])
        return httpx.Response(200, json=body) if body else super().__call__(request)


Work = Callable[..., Outcome]


@pytest.fixture
def work(tmp_path: Path) -> Work:
    """Reads the queue as a run does, and works its one request."""

    def work_it(
        task: Received = QUEUED, framer: Any = standins.frame, graph_fails: bool = False, **bodies: Any
    ) -> Outcome:
        transport = httpx.MockTransport(Holding(task, bodies))
        queue: Any = read_queue("http://service.test", transport=transport)
        connect = partial(TaskGateway, transport=transport)
        settings = Settings(
            "http://service.test", tmp_path, standins.ON, True, lambda: NOW, lambda _: None, connect=connect
        )
        [received], given = queue["tasks"], standins.agents(framer=framer)
        if not graph_fails:
            return run_task(received, given, settings).outcome
        with task_run(received, given, settings) as running:
            running._checkpoints.mkdir()  # no checkpoint file can be opened there
            return running.run(running.graph()).outcome

    return work_it


# ---------- one request ----------
def test_run_task_request_with_a_secret_tells_the_employee_to_change_it(work: Work) -> None:
    message = work(ASKED_WITH_A_SECRET).employee_message

    assert (message.endswith(CUT_SECRET_NOTICE), SECRET in message) == (True, False)


def test_run_task_request_not_covered_with_a_secret_says_so_before_the_notice(work: Work) -> None:
    clean = work(framer=standins.not_covered).employee_message

    told = work({**ASKED_WITH_A_SECRET, "task_id": "T-10"}, framer=standins.not_covered).employee_message

    assert told == f"{clean} {CUT_SECRET_NOTICE}"


def test_run_task_the_framework_fails_still_tells_of_the_secret_in_the_request(work: Work) -> None:
    message = work(ASKED_WITH_A_SECRET, graph_fails=True).employee_message

    assert message == f"{LAST_RESORT_MESSAGE} {CUT_SECRET_NOTICE}"


def test_run_task_note_with_a_secret_tells_the_employee_to_change_it(work: Work) -> None:
    note = {"note_id": "N-9", "employee_id": EMPLOYEE, "day": "2031-03-04", "text": TOLD}

    assert work(notes={"notes": [note]}).employee_message.endswith(CUT_SECRET_NOTICE)


def test_run_task_secret_in_a_private_title_adds_no_notice(work: Work) -> None:
    message = work(calendar={"events": [{**EVENT, "title": TOLD}]}).employee_message

    assert CUT_SECRET_NOTICE not in message


# ---------- a request that no run finished ----------
def test_run_queue_stopped_request_with_a_cut_adds_the_notice(tmp_path: Path) -> None:
    found = _run(Worker({"T-late": [None]}), tmp_path, queue=[WITH_A_CUT])

    assert found == (nothing_done("T-late", "travel", is_secret_cut=True),)


def test_run_queue_five_timed_out_requests_with_the_notice_and_the_service_down_stop_the_run(
    tmp_path: Path,
) -> None:
    # The run counts an outage by the last-resort message, and the notice must not hide it.
    class TimesOut(Worker):
        def __call__(self, task: Received, attempt: int, seconds: float) -> Outcome | None:
            outcome = nothing_done(task["task_id"], "it", is_secret_cut=True)
            _journal(tmp_path, _save(outcome))
            return outcome

    queue = [{**EARLY, "task_id": f"T-{number}"} for number in range(6)]

    with pytest.raises(RunStopped):
        _run(TimesOut({}), tmp_path, queue=queue, still_up=_down)
