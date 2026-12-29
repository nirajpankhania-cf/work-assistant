"""The week an employee names, worked out by code. 12 March 2031 is a Wednesday."""

from collections.abc import Iterator
from datetime import date, timedelta

import pytest

from core.router.week import WeekKind, confirmed_monday, monday_of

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


# ---------- a week the model names, for a day with no month ----------
IN_MAY = date(2031, 5, 14)  # a Wednesday. The 5th is a Monday in May, and not in April or June.


@pytest.mark.parametrize(
    "words",
    [
        "the week of Monday the 5th",
        "Mon 5th",
        "w/c Monday, the 5",
        "THURSDAY THE 8TH",
        "Monday the 5th to Friday the 9th",
        "Monday the 5th, Sunday the 11th",  # the Sunday alone could also start the next week
        "the week ending Sunday the 11th",
    ],
    ids=str,
)
def test_confirmed_monday_of_a_day_in_the_week_the_model_names_is_that_monday(words: str) -> None:
    assert confirmed_monday(words, "2031-05-05", IN_MAY) == date(2031, 5, 5)


@pytest.mark.parametrize(
    "named",
    ["2031-04-28", "2031-05-12", "2030-05-06", "2031-05-06", None, "", "Monday 5 May", "2031-05-32"],
    ids=["week_before", "week_after", "year_before", "a_tuesday", "null", "blank", "in_words", "no_such_day"],
)
def test_confirmed_monday_is_none_when_the_day_is_not_in_the_week_the_model_names(named: str | None) -> None:
    assert confirmed_monday("Monday the 5th", named, IN_MAY) is None


@pytest.mark.parametrize(
    ("words", "named"),
    [
        ("Monday the 19th", "2031-05-19"),
        ("Tuesday the 5th", "2031-05-05"),
        ("the week of the 5th", "2031-05-05"),
        ("the week I was away", "2031-05-05"),
        ("Monday 5 hours", "2031-05-05"),
        ("Monday the 5th, 8 hours a day", "2031-05-05"),
        ("Mon 05-05", "2031-05-05"),
        ("Monday the 5th to Friday the 16th", "2031-05-05"),
        # A Sunday ends one week and can start the next one.
        ("the week of Sunday the 11th", "2031-05-05"),
        # The words name a month, so main has read them already.
        ("Wednesday the 30th February", "2031-04-28"),
    ],
    ids=[
        "to_come",
        "wrong_weekday",
        "no_weekday",
        "no_day",
        "hours",
        "another_number",
        "dashes",
        "two_weeks",
        "sunday",
        "month_without_that_day",
    ],
)
def test_confirmed_monday_is_none_when_the_words_do_not_settle_the_day(words: str, named: str) -> None:
    assert confirmed_monday(words, named, IN_MAY) is None


@pytest.mark.parametrize("named", ["2031-02-03", "2031-03-03"], ids=["february", "march"])
@pytest.mark.parametrize("said_on", [SAID_ON, date(2031, 2, 26)], ids=str)
def test_confirmed_monday_of_a_day_that_fits_two_months_is_none(said_on: date, named: str) -> None:
    assert confirmed_monday("Monday the 3rd", named, said_on) is None


@pytest.mark.parametrize(
    ("words", "said_on", "monday"),
    [
        ("Monday the 30th", NEW_YEAR, date(2030, 12, 30)),
        ("Thursday the 2nd", NEW_YEAR, date(2030, 12, 30)),
        ("Tuesday the 29th", date(2028, 3, 1), date(2028, 2, 28)),
        ("Friday the 2nd", date(2031, 4, 30), date(2031, 4, 28)),
        ("Monday the 14th", IN_MAY, date(2031, 4, 14)),
    ],
    ids=["old_year", "over_the_new_year", "leap_day", "ends_next_month", "month_before"],
)
def test_confirmed_monday_near_the_end_of_a_month_is_found(words: str, said_on: date, monday: date) -> None:
    assert confirmed_monday(words, str(monday), said_on) == monday


ORDINALS = {1: "st", 2: "nd", 3: "rd", 21: "st", 22: "nd", 23: "rd", 31: "st"}


def _recent_working_days(year: int) -> Iterator[tuple[date, date]]:
    """Every working day of the month before and of this month so far, for each day of a year."""
    for number in range((date(year + 1, 1, 1) - date(year, 1, 1)).days):
        said_on = date(year, 1, 1) + timedelta(days=number)
        first = (said_on.replace(day=1) - timedelta(days=1)).replace(day=1)
        for day in (first + timedelta(days=after) for after in range((said_on - first).days + 1)):
            if day.weekday() < 5:
                yield day, said_on


@pytest.mark.parametrize(
    ("year", "asked"),
    # February has 28 days in 2031, so its days fall on the same weekdays as those of March.
    [(2028, 0), (2031, 270 + 950)],
    ids=str,
)
def test_confirmed_monday_of_every_recent_day_is_its_own_monday_or_none(year: int, asked: int) -> None:
    wrong, unread = [], 0
    for day, said_on in _recent_working_days(year):
        words, monday = f"{day:%A} the {day.day}{ORDINALS.get(day.day, 'th')}", day - timedelta(day.weekday())
        unread += confirmed_monday(words, str(monday), said_on) is None
        others = [monday + timedelta(weeks=away) for away in (-5, -4, -1, 1, 4, 5)]
        wrong += [(words, said_on, each) for each in others if confirmed_monday(words, str(each), said_on)]

    assert (wrong, unread) == ([], asked)
