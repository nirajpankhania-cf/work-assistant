"""What a worker process is told to do, for test_worker.py. A new process imports this file by its name."""

import os
import signal
import time
from collections.abc import Callable

from core.contracts import Outcome
from core.report.outcome import nothing_done
from core.run.queue import Received
from core.run.worker import RunStopped


def by_task_id() -> Callable[[Received], Outcome]:
    """Does what the task ID says, and puts its own process ID where the test can read it."""

    def work(task: Received) -> Outcome:
        match task["task_id"]:
            case "raises":
                raise ValueError("the employee's own words")
            case "cannot go on":
                raise RunStopped("no reply recorded")
            case "dies":
                os.kill(os.getpid(), signal.SIGKILL)
            case "hangs":
                time.sleep(8)  # longer than the test lets it
        return nothing_done(task["task_id"], "it").model_copy(update={"workflow_state": str(os.getpid())})

    return work


def cannot_start() -> Callable[[Received], Outcome]:
    raise ValueError("a setting's value")
