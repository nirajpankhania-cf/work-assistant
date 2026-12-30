"""The last read of every receipt, on the live mock."""

import json
import sqlite3
from contextlib import closing
from typing import Any

from core.gateway.client import TaskGateway
from core.report.message import moved_on
from core.report.outcome import CUT_SECRET_NOTICE, MIN_MESSAGE, nothing_done, with_notice
from core.run.receipts import fresh_states
from tests.command.relay import relaying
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


def _no_wait(_seconds: float) -> None:
    pass


def test_fresh_states_record_moved_since_its_receipt_shows_its_state_now(run: Run, mock: Mock) -> None:
    written: Any = run().outcome
    _approve(mock, written.receipt_ref)

    [last], _ = fresh_states([written], [TASK], Connected(mock.url), _no_wait)

    moved = written.model_copy(update={"workflow_state": "approved"})
    assert last.model_dump(exclude={"employee_message"}) == moved.model_dump(exclude={"employee_message"})


def test_fresh_states_record_that_moved_no_longer_tells_the_old_state(run: Run, mock: Mock) -> None:
    written: Any = run().outcome
    _approve(mock, written.receipt_ref)

    [last], _ = fresh_states([written], [TASK], Connected(mock.url), _no_wait)

    assert last.employee_message == moved_on(written.receipt_ref, "approved")


def test_fresh_states_record_that_moved_keeps_the_notice_about_a_cut_secret(run: Run, mock: Mock) -> None:
    clean: Any = run().outcome
    told = with_notice(clean.employee_message, is_secret_cut=True)
    _approve(mock, clean.receipt_ref)

    [last], _ = fresh_states(
        [clean.model_copy(update={"employee_message": told})], [TASK], Connected(mock.url), _no_wait
    )

    assert last.employee_message == f"{moved_on(clean.receipt_ref, 'approved')} {CUT_SECRET_NOTICE}"


def test_fresh_states_record_that_did_not_move_keeps_its_message(run: Run, mock: Mock) -> None:
    words = "The words the employee was going to get. " * 4
    written: Any = run().outcome.model_copy(update={"employee_message": words})

    [last], _ = fresh_states([written], [TASK], Connected(mock.url), _no_wait)

    assert last == written


def test_moved_on_names_the_record_and_its_state_in_words() -> None:
    text = moved_on("TR-9", "pending_owner")

    assert ("TR-9" in text, "pending owner" in text, len(text) >= MIN_MESSAGE) == (True, True, True)


def test_fresh_states_read_that_fails_once_is_tried_again(run: Run, mock: Mock) -> None:
    written: Any = run().outcome
    _approve(mock, written.receipt_ref)

    with relaying(mock, lambda _method, _path: True, fails=1) as relay:
        [last], all_read = fresh_states([written], [TASK], Connected(relay.url), _no_wait)

    assert (last.workflow_state, all_read) == ("approved", True)


def test_fresh_states_with_the_service_gone_keeps_every_state_and_stops_at_the_first_receipt() -> None:
    # Ten seconds for each of forty receipts would hold the file back for minutes.
    sent = [nothing_done(i, "it").model_copy(update={"receipt_ref": "IT-1"}) for i in ("T-1", "T-2")]
    tasks = [{"task_id": outcome.task_id, "employee_id": "E-1"} for outcome in sent]
    gone = Connected("http://127.0.0.1:9")  # nothing listens there

    assert (fresh_states(sent, tasks, gone, _no_wait), gone.made) == ((sent, False), 1)
