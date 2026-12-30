"""A task killed after `submit` ended and before `route` was told what happened (D-53). The event was held in
memory, so the second process has only the state and the journal. The mock says what is true."""

import sqlite3
from contextlib import closing, suppress
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Any

import httpx
import pytest

from core import contracts as c
from core.gateway.client import TaskGateway
from core.journal import JOURNAL_FILE, open_journal
from core.orchestration.graph import Update
from core.orchestration.state import TaskState
from core.report.message import BY_REASON
from core.report.outcome import Report
from core.run.task import Agents, run_task, task_run
from tests.joined.cases import changed as changed_draft
from tests.joined.mock import Mock
from tests.run.conftest import Killed, settings
from tests.run.standins import DRAFT, TASK, agents, worked_proposal
from tests.run.test_restart import NO_OUTCOME

pytestmark = pytest.mark.slow


def _asks_for_more_hours() -> Agents:
    """Agents whose draft the employee does not agree to."""
    draft = changed_draft(DRAFT)
    assert isinstance(draft, c.TimesheetDraft)
    return agents(lambda given: worked_proposal(given, draft))


def _drafts(state_folder: Path) -> list[str]:
    with closing(open_journal(state_folder)) as journal:
        return [draft.sealed_id for draft in journal.reader().sealed_drafts(TASK["task_id"])]


def _killed_before_the_second_route(
    mock: Mock, state_folder: Path, given: Agents | None = None, **changed: Any
) -> None:
    with (
        suppress(Killed),
        task_run(TASK, given or agents(), settings(mock, state_folder, **changed)) as running,
    ):
        bodies, passes = running.bodies(), iter(["first"])

        def route(state: TaskState) -> Update:
            if next(passes, None) is None:
                raise Killed
            return bodies.route(state)

        running.run(running.graph(replace(bodies, route=route)))


def _run_again(
    mock: Mock, state_folder: Path, given: Agents | None = None, **changed: Any
) -> tuple[c.RouteReason | None, Report]:
    """The reason that `route` gave last, and the report."""
    reasons: list[c.RouteReason | None] = []
    with task_run(TASK, given or agents(), settings(mock, state_folder, **changed)) as running:
        bodies = running.bodies()

        def verify(state: TaskState) -> Update:
            reasons.append(state.reason)
            return bodies.verify(state)

        report = running.run(running.graph(replace(bodies, verify=verify)))
    return reasons[-1], report


def test_landed_write_is_reported_with_its_receipt_by_the_next_process(
    mock: Mock, state_folder: Path
) -> None:
    _killed_before_the_second_route(mock, state_folder)

    reason, report = _run_again(mock, state_folder)

    [write] = mock.writes()
    assert (reason, report.outcome.action, report.outcome.receipt_ref) == (
        "confirmed",
        "submit",
        write["record_id"],
    )


class _LosesTheWrite(httpx.BaseTransport):
    """Every write is answered with a 504 and never reaches the mock."""

    def __init__(self) -> None:
        self._wire = httpx.HTTPTransport()

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        if (request.method, request.url.path) == ("POST", "/v1/timesheets"):
            return httpx.Response(504, json={"error": "gateway_timeout"})
        return self._wire.handle_request(request)

    def close(self) -> None:
        self._wire.close()


def test_write_that_was_uncertain_is_still_uncertain_in_the_next_process(
    mock: Mock, state_folder: Path
) -> None:
    lost = partial(TaskGateway, transport=_LosesTheWrite())
    _killed_before_the_second_route(mock, state_folder, connect=lost)

    reason, report = _run_again(mock, state_folder)

    assert (reason, report.outcome.action, mock.writes()) == ("write_uncertain", "clarify", [])


class _RefusesTheWrite(httpx.BaseTransport):
    """Every write is refused by the company system, and never reaches the mock."""

    def __init__(self) -> None:
        self._wire = httpx.HTTPTransport()

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        if (request.method, request.url.path) == ("POST", "/v1/timesheets"):
            return httpx.Response(422, json={"error": "rejected"})
        return self._wire.handle_request(request)

    def close(self) -> None:
        self._wire.close()


def test_run_task_again_after_a_refused_write_does_not_say_that_it_was_sent(
    mock: Mock, state_folder: Path
) -> None:
    given = settings(mock, state_folder, connect=partial(TaskGateway, transport=_RefusesTheWrite()))
    open_journal(state_folder).close()  # makes the tables
    with closing(sqlite3.connect(state_folder / JOURNAL_FILE)) as db, db:
        db.execute(NO_OUTCOME)  # so the queue gives the task to the next run
    run_task(TASK, agents(), given)
    with closing(sqlite3.connect(state_folder / JOURNAL_FILE)) as db, db:
        db.execute("DROP TRIGGER no_outcome")

    told = run_task(TASK, agents(), given).outcome.employee_message

    assert (BY_REASON["write_uncertain"] in told, "I sent" in told, "no answer came" in told) == (
        True,
        False,
        False,
    )


def test_write_that_was_refused_before_its_intent_is_not_reported_as_declined(
    mock: Mock, state_folder: Path
) -> None:
    _killed_before_the_second_route(mock, state_folder, writes_enabled=False)

    reason, report = _run_again(mock, state_folder, writes_enabled=False)

    assert (reason, report.outcome.action, mock.writes()) == ("writes_disabled", "clarify", [])


def test_draft_the_employee_declined_is_still_reported_as_that_decline(
    mock: Mock, state_folder: Path
) -> None:
    given = _asks_for_more_hours()
    _killed_before_the_second_route(mock, state_folder, given)

    _run_again(mock, state_folder, given=given)

    assert len(_drafts(state_folder)) == 1


def test_landed_write_is_reported_though_writes_are_off_in_the_next_process(
    mock: Mock, state_folder: Path
) -> None:
    _killed_before_the_second_route(mock, state_folder)

    _, report = _run_again(mock, state_folder, writes_enabled=False)

    [write] = mock.writes()
    assert (report.outcome.action, report.outcome.receipt_ref) == ("submit", write["record_id"])


def test_landed_write_is_named_though_the_checkpoint_file_cannot_be_read(
    mock: Mock, state_folder: Path
) -> None:
    _killed_before_the_second_route(mock, state_folder)
    (state_folder / "checkpoints.sqlite").write_bytes(b"not a database" * 100)

    with task_run(TASK, agents(), settings(mock, state_folder)) as running:
        outcome = running.run(running.graph()).outcome

    [write] = mock.writes()
    assert (outcome.receipt_ref, type(outcome)) == (write["record_id"], c.TimesheetOutcome)
