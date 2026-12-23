"""What a worker process is told to do, for test_worker.py. A new process imports this file by its name."""

import os
import time
from collections.abc import Callable

from core.contracts import Outcome
from core.report.outcome import nothing_done
from core.run.queue import Received
from core.run.worker import RunStopped, Worker


def by_task_id() -> Callable[[Received, int], Outcome]:
    """Does what the task ID says, and puts its own process ID where the test can read it."""

    def work(task: Received, attempt: int) -> Outcome:
        match task["task_id"]:
            case "raises":
                raise ValueError("the employee's own words")
            case "cannot go on":
                raise RunStopped("no reply recorded")
            case "dies":
                os._exit(9)  # as a crash does: nothing is said and nothing is cleaned up
            case "hangs":
                time.sleep(8)  # longer than the test lets it
        said = f"attempt {attempt}" if task["task_id"] == "which attempt" else str(os.getpid())
        return nothing_done(task["task_id"], "it").model_copy(update={"workflow_state": said})

    return work


def cannot_start() -> Callable[[Received, int], Outcome]:
    raise ValueError("a setting's value")


def a_run_that_waits() -> None:
    """A run whose worker is in the middle of a request. Prints the worker's process ID."""
    worker = Worker(by_task_id)
    first = worker({"task_id": "T-1"}, 1, 30)
    assert first is not None
    print(first.workflow_state, flush=True)
    worker({"task_id": "hangs"}, 1, 30)
