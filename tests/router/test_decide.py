"""The Router's action table, row by row."""

from typing import Any

import pytest

from core.agents.liaison import BudgetReached
from core.contracts import ITIntent, RequestFrame, RouteDecision, TimesheetIntent, TravelIntent, WriteResult
from core.orchestration.registry import ActionRow
from core.router.decide import WRITES, NotCovered, WriteEnded, became_incident, decide, first_action
from tests.router.events import EVENTS, LANDED, MISMATCH, NOT_LANDED, WITHHOLDS
from tests.router.rows import (
    IT_ROWS,
    TIMESHEET_ROWS,
    TRAVEL_ROWS,
    AnyProposal,
    finding,
    framed,
    need,
    nothing_drafted,
    ticket,
    trip,
)


def _route(action: Any, reason: Any, **fields: Any) -> RouteDecision:
    return RouteDecision(action=action, reason=reason, **fields)


# ---------- the plug-in's rows ----------
@pytest.mark.parametrize(
    ("rows", "proposal", "expected"),
    [
        (IT_ROWS, ticket(), _route("submit", "confirmed")),
        (IT_ROWS, ticket("K-1", findings=(finding("open_ticket"),)), _route("update_existing", "confirmed")),
        (IT_ROWS, nothing_drafted(findings=(finding("holds_access"),)), _route("no_action", "already_held")),
        (TRAVEL_ROWS, trip(), _route("submit", "confirmed")),
        (TRAVEL_ROWS, trip("P-1", findings=(finding("pending_trip_request"),)), _route("amend", "confirmed")),
        (
            TIMESHEET_ROWS,
            nothing_drafted(findings=(finding("existing_timesheet"),)),
            _route("no_action", "already_recorded"),
        ),
    ],
    ids=["new_ticket", "open_ticket", "access_held", "new_trip", "pending_trip", "timesheet_exists"],
)
def test_decide_takes_the_first_plug_in_row_that_matches(
    rows: Any, proposal: AnyProposal, expected: RouteDecision
) -> None:
    assert decide(rows, proposal) == expected


# ---------- the table itself fails ----------
CANARY = "CANARY-7f3a-text-from-the-request"


def _raises(_: AnyProposal) -> bool:
    raise ValueError(CANARY)


def _untrue_row(action: Any, reason: Any) -> ActionRow:
    return ActionRow(lambda _: True, action, reason, ())


@pytest.mark.parametrize(
    ("rows", "proposal"),
    [
        ((), ticket()),
        (IT_ROWS, nothing_drafted()),
        (IT_ROWS, None),
        ((ActionRow(_raises, "submit", "confirmed", ()), *IT_ROWS), ticket()),
        ((_untrue_row("submit", "already_held"),), ticket()),
        ((_untrue_row("clarify", "blocked"),), ticket()),
    ],
    ids=["no_rows", "no_row_matches", "no_proposal", "row_raises", "row_disagrees", "row_claims_a_blocker"],
)
def test_decide_with_no_usable_row_ends_as_an_internal_failure(
    rows: Any, proposal: AnyProposal | None
) -> None:
    assert decide(rows, proposal) == _route("clarify", "internal_failure")


def test_decide_on_a_row_that_raises_shows_nothing_of_the_error(
    caplog: pytest.LogCaptureFixture, capfd: pytest.CaptureFixture[str]
) -> None:
    caplog.set_level(0)

    decided = decide((ActionRow(_raises, "submit", "confirmed", ()),), ticket())

    assert CANARY not in "".join((decided.model_dump_json(), caplog.text, *capfd.readouterr()))


@pytest.mark.parametrize(
    ("action", "proposal"),
    [
        ("submit", nothing_drafted()),
        ("submit", ticket("K-1")),
        ("update_existing", ticket()),
        ("amend", trip()),
    ],
    ids=["no_draft", "submit_for_a_comment", "update_for_a_new_ticket", "amend_for_a_new_trip"],
)
def test_decide_on_a_row_that_names_another_write_than_the_draft_is_an_internal_failure(
    action: Any, proposal: AnyProposal
) -> None:
    assert decide((_untrue_row(action, "confirmed"),), proposal) == _route("clarify", "internal_failure")


# ---------- something is still missing ----------
@pytest.mark.parametrize(
    ("proposal", "missing"),
    [
        (nothing_drafted(blockers=("charge_code",)), ("charge_code",)),
        (nothing_drafted(needs=(need("hold", "unallocated_time"),)), ("unallocated_time",)),
        (
            nothing_drafted(blockers=("charge_code",), needs=(need("charge_code", "charge_code"),)),
            ("charge_code",),
        ),
    ],
    ids=["blocker", "question_not_settled", "both_name_it_once"],
)
def test_decide_with_an_item_missing_is_blocked_and_names_it(proposal: AnyProposal, missing: Any) -> None:
    assert decide(TRAVEL_ROWS, proposal) == _route("clarify", "blocked", missing=missing)


# ---------- the task stopped before a write ----------
@pytest.mark.parametrize(("event", "reason"), EVENTS.values(), ids=EVENTS.keys())
def test_decide_on_a_task_that_stopped_before_a_write_clarifies_with_its_reason(
    event: Any, reason: Any
) -> None:
    assert decide(IT_ROWS, ticket(), event) == _route("clarify", reason)


OUTAGES = ("node_dependency_down", "node_timeout", "no_response")


@pytest.mark.parametrize("name", OUTAGES)
def test_decide_on_a_question_that_failed_to_reach_the_employee_reports_the_failure(name: str) -> None:
    # The employee did not leave it open, so it is not "blocked", which is never tried again (§8.3).
    event, reason = EVENTS[name]

    assert decide(TRAVEL_ROWS, nothing_drafted(needs=(need("charge_code", "charge_code"),)), event) == _route(
        "clarify", reason
    )


@pytest.mark.parametrize("event", [event for event, _ in EVENTS.values()], ids=EVENTS.keys())
def test_decide_on_a_blocker_reports_it_whatever_else_stopped_the_task(event: Any) -> None:
    decided = decide(TRAVEL_ROWS, nothing_drafted(blockers=("charge_code",)), event)

    assert decided == _route("clarify", "blocked", missing=("charge_code",))


# ---------- the employee withholds ----------
def test_decide_on_a_change_the_employee_withholds_is_no_action() -> None:
    proposal = trip("P-1", findings=(finding("pending_trip_request"),))

    assert decide(TRAVEL_ROWS, proposal, WITHHOLDS) == _route("no_action", "withheld")


@pytest.mark.parametrize(
    ("rows", "proposal"), [(TRAVEL_ROWS, trip()), (IT_ROWS, ticket())], ids=["trip", "ticket"]
)
def test_decide_on_a_new_request_the_employee_withholds_stays_open_by_default(
    rows: Any, proposal: AnyProposal
) -> None:
    # Confirmed by Julian (D-47): only a change to an existing trip gives no_action.
    assert decide(rows, proposal, WITHHOLDS) == _route("clarify", "declined")


# ---------- the write ----------
@pytest.mark.parametrize("result", LANDED, ids=["written", "recovered"])
@pytest.mark.parametrize("kind", WRITES)
def test_decide_on_a_write_that_landed_reports_the_action_of_the_sealed_draft(
    kind: Any, result: WriteResult
) -> None:
    assert decide((), None, WriteEnded(kind, result)) == _route(WRITES[kind], "confirmed")


def test_decide_on_a_landed_write_ignores_a_proposal_that_already_sees_the_new_record() -> None:
    # After a crash the specialist runs again, and finds the ticket this task has just created.
    again = ticket("K-9", findings=(finding("open_ticket"),))

    assert decide(IT_ROWS, again, WriteEnded("ticket_create", LANDED[0])) == _route("submit", "confirmed")


@pytest.mark.parametrize(("result", "reason"), NOT_LANDED.values(), ids=NOT_LANDED.keys())
def test_decide_on_a_write_that_did_not_land_clarifies_with_its_reason(result: Any, reason: Any) -> None:
    assert decide(IT_ROWS, ticket(), WriteEnded("ticket_create", result)) == _route("clarify", reason)


def test_decide_on_a_confirmation_of_another_hash_clarifies_with_hash_mismatch() -> None:
    assert decide(IT_ROWS, ticket(), MISMATCH) == _route("clarify", "hash_mismatch")


@pytest.mark.parametrize(
    ("event", "reason"),
    [
        (MISMATCH, "hash_mismatch"),
        (WriteEnded("travel_create", WriteResult(status="uncertain")), "write_uncertain"),
        (WriteEnded("travel_create", LANDED[0]), "confirmed"),
    ],
    ids=["hash_mismatch", "uncertain", "landed"],
)
def test_decide_on_a_yes_already_journaled_comes_before_a_blocker(event: Any, reason: Any) -> None:
    assert decide(TRAVEL_ROWS, nothing_drafted(blockers=("charge_code",)), event).reason == reason


# ---------- the pilot does not cover it ----------
@pytest.mark.parametrize("proposal", [None, ticket(), nothing_drafted(blockers=("charge_code",))], ids=repr)
def test_decide_on_a_request_the_pilot_does_not_cover_is_no_action(proposal: AnyProposal | None) -> None:
    assert decide(IT_ROWS, proposal, NotCovered()) == _route("no_action", "unsupported")


@pytest.mark.parametrize("proposal", [None, ticket(), nothing_drafted(blockers=("charge_code",))], ids=repr)
def test_decide_on_a_request_that_cannot_be_told_is_a_clarify(proposal: AnyProposal | None) -> None:
    assert decide(IT_ROWS, proposal, NotCovered(unclear=True)) == _route("clarify", "record_unresolved")


# ---------- asked, and still not settled ----------
@pytest.mark.parametrize(
    ("reason", "expected"),
    [("history_unknown", "history_unsettled"), ("which_record", "record_unresolved")],
    ids=["history", "which_record"],
)
def test_decide_with_a_question_still_open_after_asking_clarifies_with_its_reason(
    reason: Any, expected: Any
) -> None:
    proposal = nothing_drafted(needs=(need(reason),), findings=(finding("holds_access"),))

    assert decide(IT_ROWS, proposal) == _route("clarify", expected)


def test_decide_on_an_it_request_with_no_known_level_or_owner_is_an_unresolved_record_by_default() -> None:
    # Confirmed by Julian (D-47): the plug-in says so with a `resource_unresolved` finding.
    proposal = nothing_drafted(findings=(finding("resource_unresolved"),))

    assert decide(IT_ROWS, proposal) == _route("clarify", "record_unresolved")


# ---------- what changed the Router's first reading ----------
@pytest.mark.parametrize(
    ("intent", "expected"),
    [
        (TravelIntent(kind="change"), "amend"),
        (TravelIntent(kind="new"), "submit"),
        (ITIntent(resource_mention=None, level="read", history="worked_before"), "submit"),
        (TimesheetIntent(week_start=None), "submit"),
    ],
    ids=["change_of_a_trip", "new_trip", "it", "timesheet"],
)
def test_first_action_is_what_the_request_alone_suggests(intent: Any, expected: Any) -> None:
    assert first_action(framed(intent)) == expected


@pytest.mark.parametrize(
    ("rows", "proposal", "event", "action"),
    [
        (IT_ROWS, ticket("K-1", findings=(finding("open_ticket", "F-2"),)), None, "update_existing"),
        (IT_ROWS, nothing_drafted(findings=(finding("holds_access", "F-2"),)), None, "no_action"),
        (TRAVEL_ROWS, trip("P-1", findings=(finding("pending_trip_request", "F-2"),)), None, "amend"),
        (
            TRAVEL_ROWS,
            trip("P-1", findings=(finding("pending_trip_request", "F-2"),)),
            WITHHOLDS,
            "no_action",
        ),
        (
            TIMESHEET_ROWS,
            nothing_drafted(findings=(finding("existing_timesheet", "F-2"),)),
            None,
            "no_action",
        ),
    ],
    ids=["open_ticket", "access_held", "pending_trip", "pending_trip_withheld", "timesheet_exists"],
)
def test_decide_that_changes_the_first_reading_names_the_finding_that_did(
    rows: Any, proposal: AnyProposal, event: Any, action: Any
) -> None:
    decided = decide(rows, proposal, event, first="submit")

    assert (decided.action, decided.changed_from, decided.changed_by_finding) == (action, "submit", "F-2")


@pytest.mark.parametrize(
    ("proposal", "event"),
    [
        (ticket(findings=(finding("holds_access"),)), None),
        (ticket("K-1", findings=(finding("open_ticket"),)), BudgetReached(budget="questions")),
        (ticket("K-1", findings=(finding("open_ticket"),)), NotCovered()),
    ],
    ids=["same_action", "stopped", "not_covered"],
)
def test_decide_that_no_finding_changed_names_none(proposal: AnyProposal, event: Any) -> None:
    assert decide(IT_ROWS, proposal, event, first="submit").changed_by_finding is None


# ---------- a request for access that became the report of a fault ----------
HELD = (finding("holds_access", "F-2"),)


def _asks_for_access(history: Any = "unknown") -> RequestFrame:
    return framed(ITIntent(resource_mention=None, level="read", history=history))


@pytest.mark.parametrize("history", ["unknown", "never_had", "never_tried"])
def test_became_incident_names_the_finding_that_the_access_is_held(history: Any) -> None:
    proposal = ticket(ticket_type="incident", findings=(finding("open_ticket"), *HELD))

    assert became_incident(_asks_for_access(history), proposal, answered=False) == "F-2"


@pytest.mark.parametrize(
    ("frame", "proposal"),
    [
        (_asks_for_access("worked_before"), ticket(ticket_type="incident", findings=HELD)),
        (_asks_for_access(), ticket(ticket_type="incident")),
        (_asks_for_access(), ticket("K-1", ticket_type="incident", findings=(finding("open_ticket"),))),
        (_asks_for_access(), nothing_drafted(findings=HELD)),
        (_asks_for_access(), nothing_drafted(findings=HELD, needs=(need("history_unknown"),))),
        (_asks_for_access(), ticket(findings=HELD)),
        (framed(TravelIntent(kind="new")), trip(findings=HELD)),
    ],
    ids=[
        "the_request_says_it_broke",
        "nothing_says_the_access_is_held",
        "comment_on_an_open_incident",
        "no_draft",
        "question_not_settled",
        "ordinary_access_request",
        "not_it",
    ],
)
def test_became_incident_when_no_evidence_made_it_one_names_nothing(
    frame: RequestFrame, proposal: AnyProposal
) -> None:
    assert became_incident(frame, proposal, answered=False) is None


def test_became_incident_after_the_employee_answered_names_nothing() -> None:
    proposal = ticket(ticket_type="incident", findings=HELD)

    assert became_incident(_asks_for_access(), proposal, answered=True) is None
