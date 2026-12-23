"""The last read of every receipt, on the live mock."""

import json
import sqlite3
from contextlib import closing
from typing import Any

from core.gateway.client import TaskGateway
from core.report.outcome import nothing_done
from core.run.receipts import fresh_states
from tests.joined.mock import Mock
from tests.run.conftest import Run
from tests.run.standins import TASK


class Connected:
    """Makes a gateway for each request, and counts them."""

    def __init__(self, url: str) -> None:
        self._url, self.made = url, 0

    def __call__(self, task_id: str, employee_id: str) -> TaskGateway:
        self.made += 1
        return TaskGateway(self._url, task_id, employee_id)


def _approve(mock: Mock, record_id: str) -> None:
    """A manager moves the record after the assistant sent it."""
    with closing(sqlite3.connect(mock.state)) as db, db:
        [(body,)] = db.execute("SELECT body FROM records WHERE record_id = ?", (record_id,))
        moved = json.dumps({**json.loads(body), "state": "approved"})
        db.execute("UPDATE records SET body = ? WHERE record_id = ?", (moved, record_id))


def test_fresh_states_record_moved_since_its_receipt_shows_its_state_now(run: Run, mock: Mock) -> None:
    written: Any = run().outcome
    _approve(mock, written.receipt_ref)

    [last] = fresh_states([written], [TASK], Connected(mock.url))

    assert last == written.model_copy(update={"workflow_state": "approved"})


def test_fresh_states_with_the_service_gone_keeps_every_state_after_one_try() -> None:
    # One try for each of forty receipts, ten seconds each, would hold the file back for minutes.
    sent = [nothing_done(i, "it").model_copy(update={"receipt_ref": "IT-1"}) for i in ("T-1", "T-2")]
    tasks = [{"task_id": outcome.task_id, "employee_id": "E-1"} for outcome in sent]
    gone = Connected("http://127.0.0.1:9")  # nothing listens there

    assert (fresh_states(sent, tasks, gone), gone.made) == (sent, 1)
