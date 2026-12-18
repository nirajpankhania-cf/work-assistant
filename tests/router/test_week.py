"""The week an employee names, worked out by code. 12 March 2031 is a Wednesday."""

from datetime import date

import pytest

from core.router.week import WeekKind, monday_of

SAID_ON = date(2031, 3, 12)
NEW_YEAR = date(2031, 1, 6)  # a Monday


# ---------- a week named by how long ago it was ----------
@pytest.mark.parametrize(
    ("kind", "monday"),
    [("this", date(2031, 3, 10)), ("last", date(2031, 3, 3)), ("before_last", date(2031, 2, 24))],
    ids=str,
)
def test_monday_of_a_relative_week_counts_back_from_the_day_it_was_said(kind: WeekKind, monday: date) -> None:
    assert monday_of("the week in question", kind, SAID_ON) == monday


def test_monday_of_last_week_said_on_the_first_monday_of_a_year_is_in_the_old_year() -> None:
    assert monday_of("last week", "last", NEW_YEAR) == date(2030, 12, 30)
