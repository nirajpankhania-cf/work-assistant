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


# ---------- a day with no month ----------
IN_MAY = date(2031, 5, 14)  # a Wednesday. The 5th is a Monday in May, and not in April or June.


@pytest.mark.parametrize(
    "words",
    [
        "the one starting Monday the 5th",
        "w/c Mon 5th",
        "the week of Monday 5",
        "Tues, 6th",
        "Mon 5th to Fri 9th",
    ],
    ids=str,
)
def test_monday_of_a_weekday_and_a_day_that_fit_one_week_is_found(words: str) -> None:
    assert monday_of(words, "dated", IN_MAY) == date(2031, 5, 5)


@pytest.mark.parametrize(
    ("words", "said_on"),
    [
        # 3 February and 3 March 2031 are both Mondays.
        ("Monday the 3rd", SAID_ON),
        ("Monday the 32nd", IN_MAY),
        ("Tuesday the 5th", IN_MAY),
        # 31 March is a Monday, and the words name April.
        ("Monday 31 April", date(2031, 4, 9)),
        ("the 5th", IN_MAY),
        ("Monday at 9:05", IN_MAY),
        # Only 9 June fits, and nobody has worked that week yet.
        ("Monday the 9th", IN_MAY),
    ],
    ids=[
        "two_weeks_fit",
        "not_a_date",
        "wrong_weekday",
        "month_without_that_day",
        "no_weekday",
        "a_time",
        "to_come",
    ],
)
def test_monday_of_a_day_with_no_month_that_settles_no_week_is_none(words: str, said_on: date) -> None:
    assert monday_of(words, "dated", said_on) is None


def test_monday_of_last_week_whose_words_name_a_day_in_it_is_last_week() -> None:
    # 3 February is a Monday too, and "last week" settles which month is meant.
    assert monday_of("last week, the one starting Monday the 3rd", "last", SAID_ON) == date(2031, 3, 3)


@pytest.mark.parametrize("words", ["last week, Monday the 12th", "last week, the 12th"], ids=str)
def test_monday_of_last_week_whose_words_name_a_day_in_another_week_is_none(words: str) -> None:
    assert monday_of(words, "last", IN_MAY) is None


def test_monday_of_a_week_that_ends_in_the_next_month_is_found() -> None:
    assert monday_of("the week ending Friday the 2nd", "dated", date(2031, 4, 30)) == date(2031, 4, 28)


def test_monday_of_last_week_whose_words_name_a_day_with_no_weekday_is_last_week() -> None:
    assert monday_of("last week, the 5th to the 9th", "last", IN_MAY) == date(2031, 5, 5)


# ---------- what the rest of the message says about a week with no month ----------
def test_monday_of_a_dated_week_that_the_message_calls_last_week_is_none_when_it_is_this_week() -> None:
    message = "My timesheet for last week, the one starting Monday the 12th"

    assert monday_of("Monday the 12th", "dated", IN_MAY, message) is None


@pytest.mark.parametrize(
    ("message", "monday"),
    [
        ("Last week please, the one starting Monday the 3rd", date(2031, 3, 3)),
        ("The week before last, starting Monday the 3rd", None),
        ("This week, starting Monday the 3rd", None),
        ("Next week, starting Monday the 3rd", None),
        ("The one starting Monday the 3rd", None),
    ],
    ids=["agrees", "before_last", "this", "next", "not_said"],
)
def test_monday_of_a_day_that_fits_two_weeks_is_found_only_when_the_message_settles_it(
    message: str, monday: date | None
) -> None:
    assert monday_of("Monday the 3rd", "dated", SAID_ON, message) == monday


@pytest.mark.parametrize("kind", ["last", "dated"], ids=str)
def test_monday_of_last_week_that_the_message_dates_to_this_week_is_none(kind: WeekKind) -> None:
    message = "Last week's timesheet please, the one starting Monday the 12th"

    assert monday_of("Last week", kind, IN_MAY, message) is None


def test_monday_of_a_dated_week_whose_copied_words_leave_out_the_day_is_read_from_the_message() -> None:
    message = "Last week's timesheet please, the one starting Monday the 5th"

    assert monday_of("Last week", "dated", IN_MAY, message) == date(2031, 5, 5)


def test_monday_of_last_week_is_not_changed_by_a_day_that_names_no_week() -> None:
    message = "Last week's timesheet please, I need it by Friday the 16th"

    assert monday_of("Last week", "last", IN_MAY, message) == date(2031, 5, 5)


def test_monday_of_a_dated_week_that_only_another_day_of_the_message_could_settle_is_none() -> None:
    message = "Hours for the week I was away. I need it by Friday the 9th"

    assert monday_of("the week I was away", "dated", IN_MAY, message) is None
