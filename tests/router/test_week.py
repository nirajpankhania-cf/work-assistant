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


# ---------- a week named by a date ----------
@pytest.mark.parametrize(
    "words",
    [
        "the week beginning 2031-03-03",
        "the week of Thursday 6 March",
        "week ending March 7th",
        "the 5th of March",
        "3-7 March",
        "March 3 to 7",
        "4 Mar 2031",
    ],
    ids=str,
)
def test_monday_of_a_dated_week_is_the_monday_before_any_day_in_it(words: str) -> None:
    assert monday_of(words, "dated", SAID_ON) == date(2031, 3, 3)


def test_monday_of_a_date_with_no_year_takes_the_nearest_year() -> None:
    assert monday_of("the week of 30 December", "dated", NEW_YEAR) == date(2030, 12, 30)


def test_monday_of_a_date_with_its_year_keeps_that_year() -> None:
    assert monday_of("the week of 6 March 2030", "dated", SAID_ON) == date(2030, 3, 4)


def test_monday_of_a_slash_date_that_can_be_read_one_way_is_found() -> None:
    assert monday_of("w/c 24/02", "dated", SAID_ON) == date(2031, 2, 24)


# ---------- words that do not settle on one week ----------
@pytest.mark.parametrize(
    "words",
    ["the week of 03/04", "3-14 March", "28 February to 6 March", "31 February", "the week I was away"],
    ids=str,
)
def test_monday_of_words_that_fit_no_single_week_is_none(words: str) -> None:
    assert monday_of(words, "dated", SAID_ON) is None


def test_monday_of_a_relative_week_whose_words_name_another_date_is_none() -> None:
    assert monday_of("last week, 24 February", "last", SAID_ON) is None


def test_monday_of_a_week_starting_on_a_weekend_is_none() -> None:
    # Sunday 2 March: some calendars start the week there, and then it is the week of the 3rd.
    assert monday_of("the week starting 2 March", "dated", SAID_ON) is None


def test_monday_of_a_week_ending_on_a_weekend_is_the_monday_before() -> None:
    assert monday_of("the week ending 9 March", "dated", SAID_ON) == date(2031, 3, 3)
