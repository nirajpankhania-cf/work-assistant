"""What the `route` body writes, with the real action table. The edge out of `route` reads only this."""

from datetime import date, timedelta

import pytest

from core import contracts as c
from core.agents.liaison import BudgetReached, Closed, NotShown, SecondDraftRefused
from core.guards.preflight import Refused
from core.orchestration.registry import EvidenceRead
from core.router.decide import Event, NotCovered, WriteEnded, decide
from core.run.task import _windows, in_state, routed
from tests.run.standins import DRAFT, FACTS, TASK, Timesheet, frame, spec

ROWS = spec().action_rows
PROPOSAL = Timesheet(facts=FACTS, draft=DRAFT, write_extras=c.TimesheetExtras())
SEALED = "T-1/draft-1"


def _write(status: str) -> WriteEnded:
    landed = {"record_id": "TS-1", "state": "submitted"} if status in ("written", "recovered") else {}
    return WriteEnded(
        kind="timesheet_create", result=c.WriteResult.model_validate({"status": status, **landed})
    )


EVENTS: dict[str, Event] = {
    "not covered": NotCovered(),
    "cannot be told": NotCovered(unclear=True),
    "a node failed": c.NodeError(node="confirm", kind="bug"),
    "preflight refused": Refused(check="code_exists", field=None),
    "declined": c.Declined(sealed_id=SEALED, reading="unknown"),
    "second draft refused": SecondDraftRefused(sealed_id=SEALED, reason="no_field_named"),
    "questions spent": BudgetReached(budget="questions"),
    "confirmations spent": BudgetReached(budget="confirmations"),
    "channel closed": Closed(kind="no_response"),
    "not shown": NotShown(sealed_id=SEALED),
    "write written": _write("written"),
    "write recovered": _write("recovered"),
    "write uncertain": _write("uncertain"),
    "write refused": _write("refused"),
}


# ---------- routed ----------
def test_routed_with_no_event_plans_the_write_with_no_write_status() -> None:
    update = routed(decide(ROWS, PROPOSAL, None), None)

    assert (update["reason"], update["write_status"]) == ("confirmed", None)


@pytest.mark.parametrize("event", EVENTS, ids=str)
def test_routed_after_any_event_never_says_confirmed_with_no_write_status(event: str) -> None:
    update = routed(decide(ROWS, PROPOSAL, EVENTS[event]), EVENTS[event])

    assert (update["reason"], update["write_status"]) != ("confirmed", None)


def test_routed_after_a_landed_write_keeps_its_status_and_receipt() -> None:
    update = routed(decide(ROWS, PROPOSAL, EVENTS["write written"]), EVENTS["write written"])

    assert (update["reason"], update["write_status"], update["receipt_ref"]) == (
        "confirmed",
        "written",
        "TS-1",
    )


# ---------- in_state ----------
def test_in_state_writes_a_sealed_id_with_no_slash() -> None:
    assert in_state("T-1/draft-1") == "T-1|draft-1"


# ---------- _windows ----------
WEEK = (EvidenceRead(route="/v1/employees/{id}/calendar", window="request_week"),)


def test_windows_for_a_timesheet_week_is_its_seven_days() -> None:
    first: date = DRAFT.week_start

    assert _windows(frame(TASK), WEEK) == [(first, first + timedelta(days=6), ("calendar",))]


def test_windows_with_no_week_read_in_the_plan_is_empty() -> None:
    assert _windows(frame(TASK), ()) == []


def test_windows_for_a_window_the_evidence_agent_picks_is_not_built() -> None:
    plan = (EvidenceRead(route="/v1/employees/{id}/calendar", window="before_request"),)

    with pytest.raises(NotImplementedError):
        _windows(frame(TASK), plan)
