"""Run by test_kill.py in a process of its own, against the live mock the test is serving.

usage: kill_child.py <service url> <state folder> <mode>

  die_before_the_write  runs the worked task. The employee confirms; when the graph starts `submit`, the child
                        says "ready" and waits to be killed, before the write boundary is called.
  run                   a second process on the same state folder. Runs the task and prints its report.
"""

import sys
import time
from dataclasses import replace
from pathlib import Path

from core.orchestration.graph import Update
from core.orchestration.state import TaskState
from core.run.task import Settings, run_task, task_run
from tests.run.conftest import NOW
from tests.run.standins import ON, TASK, agents

LONGER_THAN_ANY_TEST = 60


def _hold(_state: TaskState) -> Update:
    print("ready: submit started", flush=True)
    time.sleep(LONGER_THAN_ANY_TEST)
    raise AssertionError("the test did not kill this process")


def main(url: str, state_folder: Path, mode: str) -> None:
    settings = Settings(
        service_url=url,
        state_folder=state_folder,
        on=ON,
        writes_enabled=True,
        now=lambda: NOW,
        wait=lambda _: None,
    )
    if mode == "run":
        print(run_task(TASK, agents(), settings).model_dump_json(), flush=True)
        return
    with task_run(TASK, agents(), settings) as running:
        running.run(running.graph(replace(running.bodies(), submit=_hold)))


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]), sys.argv[3])
