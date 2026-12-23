"""Run by test_kill.py in a process of its own, against the live mock the test is serving.

usage: kill_child.py <service url> <state folder> <task id> <point>

The child runs the task through the real wiring. At its point it says "ready" and waits to be killed:

  after_gather         the evidence is read, and the specialist has not started
  before_the_confirm   the draft is sealed, and nobody was asked
  after_confirm        the employee's yes is journaled, and `submit` has not started
  before_the_post      the write intent is journaled, and nothing was sent
  before_the_response  the service has saved the write, and the reply has not reached the assistant
  after_the_write      the receipt is journaled, and the graph has not saved that `submit` ended
  before_the_second_route
                       `submit` ended and is saved, and `route` was not told what happened (D-53)
  after_the_route      `route` has said that the write landed, and nothing is reported yet
  after_the_report     the outcome is journaled, and the graph has not saved that `report` ended
  run                  no kill: a second process on the same state folder. Prints its report.
"""

import sys
import time
from collections.abc import Callable
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import NoReturn

import httpx

from core.gateway.client import TaskGateway
from core.orchestration.graph import Bodies, Update
from core.orchestration.state import TaskState
from core.run.task import run_task, task_run
from tests.conformance.plugins import QUEUE, agents_for, settings_for

LONGER_THAN_ANY_TEST = 60


def _hold(point: str) -> NoReturn:
    print(f"ready: {point}", flush=True)
    time.sleep(LONGER_THAN_ANY_TEST)
    raise AssertionError("the test did not kill this process")


class _HoldsAtThePost(httpx.BaseTransport):
    def __init__(self, point: str) -> None:
        self._wire, self._point = httpx.HTTPTransport(), point

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        is_write = request.method == "POST" and not path.endswith(("/questions", "/confirmations"))
        if is_write and self._point == "before_the_post":
            _hold(self._point)
        response = self._wire.handle_request(request)
        if is_write and self._point == "before_the_response":
            response.read()
            _hold(self._point)
        return response


def _stopping(bodies: Bodies, point: str) -> Bodies:
    def hold(_state: TaskState) -> Update:
        _hold(point)

    def then_hold(body: Callable[[TaskState], Update]) -> Callable[[TaskState], Update]:
        def run_and_hold(state: TaskState) -> Update:
            body(state)
            _hold(point)

        return run_and_hold

    def second_route(state: TaskState) -> Update:
        return bodies.route(state) if state.write_status is None else hold(state)

    match point:
        case "after_gather":
            return replace(bodies, specialist=hold)
        case "before_the_confirm":
            return replace(bodies, confirm=hold)
        case "after_confirm":
            return replace(bodies, submit=hold)
        case "after_the_write":
            return replace(bodies, submit=then_hold(bodies.submit))
        case "before_the_second_route":
            return replace(bodies, route=second_route)
        case "after_the_route":
            return replace(bodies, verify=hold)
        case "after_the_report":
            return replace(bodies, report=then_hold(bodies.report))
    return bodies


def main(url: str, state_folder: Path, task_id: str, point: str) -> None:
    task, agents = QUEUE[task_id], agents_for(task_id)
    if point == "run":
        print(run_task(task, agents, settings_for(url, state_folder)).model_dump_json(), flush=True)
        return
    connect = partial(TaskGateway, transport=_HoldsAtThePost(point))
    with task_run(task, agents, settings_for(url, state_folder, connect=connect)) as running:
        running.run(running.graph(_stopping(running.bodies(), point)))


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]), sys.argv[3], sys.argv[4])
