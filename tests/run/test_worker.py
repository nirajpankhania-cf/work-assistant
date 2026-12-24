"""The process that works the requests: a real one, with stand-in work (worker_starts.py)."""

import os
import subprocess
import sys
import time
from collections.abc import Iterator

import pytest

from core.contracts import Outcome
from core.run.worker import RunStopped, Worker
from tests.contracts.support import ROOT
from tests.run.worker_starts import by_task_id, cannot_start

LONG = 30.0  # seconds. Never waited for: it is only the most a request may take.


def _task(task_id: str) -> dict[str, str]:
    return {"task_id": task_id}


@pytest.fixture
def worker() -> Iterator[Worker]:
    made = Worker(by_task_id)
    yield made
    made.stop()


def _named(outcome: Outcome | None) -> str | None:
    return outcome.task_id if outcome else None


def _is_running(process_id: int) -> bool:
    if sys.platform == "win32":  # there `os.kill` with 0 is a Ctrl-C and not a question
        asked = ["tasklist", "/FI", f"PID eq {process_id}", "/NH"]
        return str(process_id) in subprocess.run(asked, capture_output=True, text=True, check=True).stdout
    try:
        os.kill(process_id, 0)
    except ProcessLookupError:
        return False
    return True


# ---------- a request that ends ----------
def test_worker_passes_the_attempt_on(worker: Worker) -> None:
    outcome = worker(_task("which attempt"), 2, LONG)

    assert outcome is not None and outcome.workflow_state == "attempt 2"


def test_worker_answers_with_the_outcome_of_the_request(worker: Worker) -> None:
    assert _named(worker(_task("T-1"), 1, LONG)) == "T-1"


# ---------- a request that does not end ----------
@pytest.mark.parametrize("trouble", ["raises", "dies"])
def test_worker_goes_on_after_a_request_with_no_outcome(worker: Worker, trouble: str) -> None:
    ended = [worker(_task(trouble), 1, LONG), worker(_task("T-2"), 1, LONG)]

    assert [_named(outcome) for outcome in ended] == [None, "T-2"]


def test_worker_request_over_its_seconds_is_stopped(worker: Worker) -> None:
    warm = worker(_task("T-1"), 1, LONG)
    assert warm is not None
    began = time.monotonic()

    ended = worker(_task("hangs"), 1, 0.2)

    # The outcome names the process that worked it, so the test can see that it is no longer there.
    assert (ended, time.monotonic() - began < 5, _is_running(int(warm.workflow_state))) == (None, True, False)


# ---------- a run that cannot go on ----------
def test_worker_that_cannot_start_stops_the_run() -> None:
    broken = Worker(cannot_start)

    with pytest.raises(RunStopped, match="could not start: ValueError"):
        broken(_task("T-1"), 1, LONG)


def test_worker_whose_work_says_the_run_cannot_go_on_stops_the_run(worker: Worker) -> None:
    with pytest.raises(RunStopped, match="no reply recorded"):
        worker(_task("cannot go on"), 1, LONG)


# ---------- a run that is killed ----------
def test_worker_ends_when_its_run_is_killed() -> None:
    # Otherwise it would go on with its request beside the next run.
    code = "from tests.run.worker_starts import a_run_that_waits as run\nif __name__ == '__main__': run()"
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT), str(ROOT / "src")])}
    run = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True, env=env)
    with run:
        assert run.stdout is not None
        process_id = int(run.stdout.readline())
        run.kill()

    until = time.monotonic() + 3
    while _is_running(process_id) and time.monotonic() < until:
        time.sleep(0.01)
    assert not _is_running(process_id)
