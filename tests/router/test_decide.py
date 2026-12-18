"""The Router's action table, row by row."""

from typing import Any

import pytest

from core.contracts import RouteDecision
from core.orchestration.registry import ActionRow
from core.router.decide import decide
from tests.router.rows import (
    IT_ROWS,
    TIMESHEET_ROWS,
    TRAVEL_ROWS,
    AnyProposal,
    finding,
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
