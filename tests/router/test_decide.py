"""The Router's action table, row by row."""

from typing import Any

import pytest

from core.contracts import RouteDecision
from core.router.decide import decide
from tests.router.rows import (
    IT_ROWS,
    TIMESHEET_ROWS,
    TRAVEL_ROWS,
    AnyProposal,
    finding,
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
