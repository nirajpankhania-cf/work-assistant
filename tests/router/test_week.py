"""The week an employee names, worked out by code. 12 March 2031 is a Wednesday."""

from collections import Counter
from collections.abc import Iterator
from datetime import date, timedelta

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
    ("words", "message"),
    [
        ("the week before Monday the 5th", "My timesheet for the week before Monday the 5th"),
        ("Monday the 5th", "My timesheet for the week before Monday the 5th"),
        ("the one starting Monday the 5th", "The week before the one starting Monday the 5th"),
        ("Monday the 5th", "My timesheet for the week after Monday the 5th"),
        ("the week of Monday the 5th", "Everything except the week of Monday the 5th"),
    ],
    ids=["before", "before_cut_short", "before_the_one", "after", "except"],
)
def test_monday_of_a_day_that_only_points_at_another_week_is_none(words: str, message: str) -> None:
    assert monday_of(words, "dated", IN_MAY, message) is None


@pytest.mark.parametrize(
    "message",
    [
        "The week starting Monday the 5th in February",
        "The week starting Monday the 5th (February)",
        "The week starting Mon 05-02-2031",
        "The week starting Monday 5-2",
        "My timesheet from February is missing, the week starting Monday the 5th.",
    ],
    ids=["after_it", "in_brackets", "dashes_and_year", "dashes", "elsewhere"],
)
def test_monday_of_a_day_whose_message_names_another_month_is_none(message: str) -> None:
    words = message.partition(" in ")[0].partition(" (")[0]

    assert monday_of(words, "dated", IN_MAY, message) is None


@pytest.mark.parametrize(
    "message",
    [
        "Timesheet for the week I was away. I sent the last one on Monday the 5th.",
        "Timesheet for the week I was away. The week of Monday the 5th is already in.",
    ],
    ids=["sent_on", "already_in"],
)
def test_monday_of_words_with_no_day_is_not_settled_by_a_day_elsewhere(message: str) -> None:
    assert monday_of("the week I was away", "dated", IN_MAY, message) is None


@pytest.mark.parametrize(
    ("words", "message"),
    [
        ("last week, Mon 8 hours, Tue 8 hours", "My hours for last week, Mon 8 hours, Tue 8 hours"),
        ("Last week", "Last week's timesheet please. I sent the previous one on the 28th."),
        ("last week", "Please file last week. The week of the 28th is already in."),
        ("last week", "My hours for last week. I need it this week, Friday 5 pm at the latest."),
        ("Last week the 22nd floor was shut", "Last week the 22nd floor was shut, so I was at home."),
    ],
    ids=["hours", "previous_one", "already_in", "a_deadline", "a_floor"],
)
def test_monday_of_last_week_is_last_week_whatever_other_numbers_are_there(words: str, message: str) -> None:
    assert monday_of(words, "last", IN_MAY, message) == date(2031, 5, 5)


def test_monday_of_hours_beside_a_weekday_is_none() -> None:
    # 28 April is a Monday, so a bare number would name a week here.
    assert (
        monday_of("the week I did Monday 28 hours", "dated", IN_MAY, "The week I did Monday 28 hours") is None
    )


def test_monday_of_a_day_that_fits_two_months_is_not_settled_by_last_week() -> None:
    # 3 February and 3 March 2031 are both Mondays, and last week is the week of 3 March.
    message = "I was on leave last week. Please send in the week starting Monday the 3rd"

    assert monday_of("the week starting Monday the 3rd", "dated", SAID_ON, message) is None


@pytest.mark.parametrize(
    ("words", "message"),
    [
        ("the week of Monday the 5th", "My timesheet for the week of Monday the 5th please"),
        ("Monday the 5th", "Submit the week starting Monday the 5th"),
        ("the one starting Monday the 5th", "The timesheet I need is the one starting Monday the 5th."),
        ("wk commencing Mon 5th", "timesheet, wk commencing Mon 5th"),
        ("w/c Mon the 5", "timesheet, w/c Mon the 5"),
        ("the week that began on Tues, 6th", "Submit the week that began on Tues, 6th"),
        ("the week ending Friday the 9th", "Submit the week ending Friday the 9th"),
    ],
    ids=["of", "cut_short", "the_one", "short_words", "w_c", "began_on", "ending"],
)
def test_monday_of_a_week_named_by_a_weekday_and_its_day_is_found(words: str, message: str) -> None:
    assert monday_of(words, "dated", IN_MAY, message) == date(2031, 5, 5)


POINTS_ELSEWHERE = [
    *("before", "after", "following", "previous", "prior", "preceding", "next", "earlier", "later", "since"),
    *("until", "till", "between", "up to", "onwards", "not", "no", "never", "haven't", "don\u2019t", "didnt"),
    *("except", "excluding", "without", "skip", "ignore", "forget", "but", "instead", "rather", "other"),
    *("another", "each", "every", "both", "last", "current", "same as", "like", "copy", "plus", "already"),
    *(
        "was",
        "were",
        "sent",
        "did",
        "done",
        "went",
        "filed",
        "finished",
        "signed off",
        "approved",
        "rejected",
    ),
    *("paid", "is in", "you submitted", "is submitted", "ago", "month", "year", "quarter", "fortnight"),
    *("[withheld]", "the third", "the fourteenth", "the twentieth", "February", "12", "12th", "2030"),
]


@pytest.mark.parametrize("doubt", POINTS_ELSEWHERE, ids=str)
def test_monday_of_a_day_is_none_when_the_message_holds_a_doubt(doubt: str) -> None:
    message = f"My timesheet please, {doubt} the one starting Monday the 5th"

    assert monday_of("the one starting Monday the 5th", "dated", IN_MAY, message) is None


def test_monday_of_copied_words_that_leave_out_the_day_is_none() -> None:
    message = "My days off please. Sam wants the one starting Monday the 5th"

    assert monday_of("My days off", "dated", IN_MAY, message) is None


# ---------- what the message says about other weeks ----------
@pytest.mark.parametrize(
    "message",
    [
        "My timesheet for this week, the one starting Monday the 5th",
        "I was on leave this week. Send the one starting Monday the 5th",
        "This week starting Monday the 5th",
        "The week I was away, the one starting Monday the 5th",
        "The two weeks from the one starting Monday the 5th",
    ],
    ids=["this_week", "in_passing", "in_one_phrase", "a_week_with_no_name", "weeks"],
)
def test_monday_of_a_day_is_none_when_the_message_speaks_of_another_week(message: str) -> None:
    assert monday_of("starting Monday the 5th", "dated", IN_MAY, message) is None


@pytest.mark.parametrize(
    "message",
    ["Do last week's timesheet, the one starting Monday the 5th", "the last wk starting Monday the 5th"],
    ids=["the_one", "in_one_phrase"],
)
def test_monday_of_a_day_that_agrees_with_last_week_is_found(message: str) -> None:
    assert monday_of("starting Monday the 5th", "dated", IN_MAY, message) == date(2031, 5, 5)


# ---------- which days a week with no month can hold ----------
@pytest.mark.parametrize(
    ("words", "said_on"),
    [
        ("the week of Tuesday the 5th", IN_MAY),
        ("the week of Monday the 32nd", IN_MAY),
        ("last week, the week of Tuesday the 5th", IN_MAY),
        ("the week around Monday the 5th", IN_MAY),
        ("the week of the 5th", IN_MAY),
        ("the week of Monday. The 5th floor is shut", IN_MAY),
        ("the week of Monday 5", IN_MAY),
        # 9 June is a Monday, and nobody has worked that week yet.
        ("the week of Monday the 9th", IN_MAY),
        ("the week of Monday the 19th", IN_MAY),
        # 3 February and 3 March are both Mondays.
        ("the week of Monday the 3rd", SAID_ON),
        # The same two, said before the second.
        ("the week of Monday the 3rd", date(2031, 3, 1)),
        ("the week of Monday the 3rd", date(2031, 2, 26)),
        # A Sunday can start a week or end one.
        ("the week of Sunday the 4th", IN_MAY),
        ("the week starting Saturday the 3rd", IN_MAY),
        # The seven days before it, or the week it is in.
        ("the week ending Monday the 5th", IN_MAY),
    ],
    ids=[
        "wrong_weekday",
        "not_a_date",
        "wrong_weekday_in_last_week",
        "another_word_in_between",
        "no_weekday",
        "two_sentences",
        "bare_number",
        "to_come_next_month",
        "to_come_this_month",
        "two_past_weeks",
        "one_past_and_one_to_come",
        "one_past_and_one_to_come_next_month",
        "sunday",
        "starts_on_saturday",
        "ends_on_monday",
    ],
)
def test_monday_of_a_day_that_settles_no_single_week_is_none(words: str, said_on: date) -> None:
    assert monday_of(words, "dated", said_on, words) is None


@pytest.mark.parametrize(
    ("words", "said_on", "monday"),
    [
        ("the week of Monday the 30th", NEW_YEAR, date(2030, 12, 30)),
        ("the week of Thursday the 2nd", NEW_YEAR, date(2030, 12, 30)),
        ("the week of Tuesday the 29th", date(2028, 3, 1), date(2028, 2, 28)),
        ("the week ending Friday the 2nd", date(2031, 4, 30), date(2031, 4, 28)),
        ("the week ending Sunday the 11th", IN_MAY, date(2031, 5, 5)),
        ("the week of Monday the 12th", IN_MAY, date(2031, 5, 12)),
        ("the week of Monday the 14th", IN_MAY, date(2031, 4, 14)),
    ],
    ids=[
        "old_year",
        "over_the_new_year",
        "leap_day",
        "ends_next_month",
        "ends_on_sunday",
        "this_week",
        "month_before",
    ],
)
def test_monday_of_a_day_near_the_end_of_a_month_is_found(words: str, said_on: date, monday: date) -> None:
    assert monday_of(words, "dated", said_on, words) == monday


def _working_days_said_later(year: int) -> Iterator[tuple[date, date]]:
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
    [(2028, {}), (2031, {2: 270, 3: 950})],
    ids=str,
)
def test_monday_of_every_recent_day_of_a_year_is_its_own_monday_or_none(
    year: int, asked: dict[int, int]
) -> None:
    wrong, unread = [], Counter[int]()
    for day, said_on in _working_days_said_later(year):
        words = f"the week of {day:%A} the {day.day}{'th' if day.day > 3 else ''}"
        monday = monday_of(words, "dated", said_on, words)
        unread[said_on.month] += monday is None
        if monday not in (None, day - timedelta(days=day.weekday())):
            wrong.append((words, said_on, monday))

    assert (wrong, +unread) == ([], asked)
