"""The process that works the requests: a real one, with stand-in work (worker_starts.py)."""

from collections.abc import Iterator

import pytest

from core.contracts import Outcome
from core.run.worker import Worker
from tests.run.worker_starts import by_task_id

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


# ---------- a request that ends ----------
def test_worker_answers_with_the_outcome_of_the_request(worker: Worker) -> None:
    assert _named(worker(_task("T-1"), LONG)) == "T-1"
