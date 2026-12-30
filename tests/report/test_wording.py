"""How the employee message writes amounts, days and names. Every value is invented."""

from datetime import date

import pytest

from core.report import wording


# ---------- amounts of time ----------
@pytest.mark.parametrize(
    ("minutes", "written"),
    [
        (2310, "38 hours 30 minutes"),
        (2400, "40 hours"),
        (60, "1 hour"),
        (45, "45 minutes"),
        (61, "1 hour 1 minute"),
    ],
)
def test_duration_minutes_are_written_in_hours_and_minutes(minutes: int, written: str) -> None:
    assert wording.duration(minutes) == written


# ---------- days ----------
def test_day_is_written_with_its_weekday_and_month_and_no_year() -> None:
    assert wording.day(date(2031, 3, 3)) == "Monday 3 March"


def test_day_of_a_range_across_two_years_is_written_with_its_year() -> None:
    assert wording.day(date(2031, 12, 29), date(2032, 1, 4)) == "Monday 29 December 2031"
