"""The run over the whole queue, with a stand-in for the process that works one request."""

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from core.contracts import Outcome
from core.report.outcome import nothing_done
from core.run.queue import Received
from core.run.runner import Limits, run_queue

LATE = {"task_id": "T-late", "received_at": "2031-03-07T10:00:00Z", "utterance": "Book me a flight"}
EARLY = {"task_id": "T-early", "received_at": "2031-03-07T09:00:00Z", "utterance": "I need access"}
QUEUE = (LATE, EARLY)
LIMITS = Limits(request_seconds=60, run_seconds=600)


def _done(task_id: str) -> Outcome:
    return nothing_done(task_id, "it").model_copy(
        update={"action": "no_action", "workflow_state": "no_request"}
    )


class Worker:
    """Gives each request the next of its answers, or None as for a request that was stopped."""

    def __init__(self, answers: dict[str, list[Outcome | None]], takes: float = 0) -> None:
        self._answers, self._takes, self.now = answers, takes, 0.0
        self.asked: list[tuple[str, float]] = []

    def __call__(self, task: Received, seconds: float) -> Outcome | None:
        self.asked.append((task["task_id"], seconds))
        self.now += self._takes
        return self._answers[task["task_id"]].pop(0)


def _both() -> dict[str, list[Outcome | None]]:
    return {task["task_id"]: [_done(task["task_id"])] for task in QUEUE}


def _run(worker: Worker, folder: Path, limits: Limits = LIMITS, **given: Any) -> Sequence[Outcome]:
    defaults: dict[str, Any] = {
        "clock": lambda: worker.now,
        "keep": lambda _: None,
        "fresh": lambda outcomes: outcomes,
        "tell": lambda _id, _outcome: None,
    }
    return run_queue(QUEUE, worker, folder, limits, **{**defaults, **given})


# ---------- one outcome for each request ----------
def test_run_queue_gives_one_outcome_for_each_request_in_queue_order(tmp_path: Path) -> None:
    found = _run(Worker(_both()), tmp_path)

    assert found == (_done("T-late"), _done("T-early"))


def test_run_queue_works_the_oldest_request_first(tmp_path: Path) -> None:
    worker = Worker(_both())

    _run(worker, tmp_path)

    assert [task_id for task_id, _ in worker.asked] == ["T-early", "T-late"]


def test_run_queue_request_with_no_outcome_is_a_clarify_of_its_nearest_workflow(tmp_path: Path) -> None:
    worker = Worker({"T-early": [_done("T-early")], "T-late": [None]})

    found = _run(worker, tmp_path)

    assert found == (nothing_done("T-late", "travel"), _done("T-early"))
