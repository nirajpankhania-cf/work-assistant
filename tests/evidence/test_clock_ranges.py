"""An amount of work stated as a clock range: what is one, and what only looks like one (D-72)."""

import pytest

from core.agents.evidence import minutes_stated

# ---------- a range that is read ----------


@pytest.mark.parametrize(
    ("quote", "minutes"),
    [
        ("Pier audit, 09:00-12:30", 210),
        ("pier audit from 9:15 to 11:00", 105),
        ("08:45 \N{EN DASH} 10:00 invoices", 75),
        ("14:00 till 16:20 on the pier audit", 140),
    ],
    ids=["hyphen", "to", "spaced dash", "till"],
)
def test_minutes_stated_two_times_with_minutes_give_the_time_between(quote: str, minutes: int) -> None:
    assert minutes_stated(quote) == minutes


@pytest.mark.parametrize(
    ("quote", "minutes"),
    [
        ("9:30-1:00 pier audit", 210),
        ("10:15 to 2 on the pier audit", 225),
        ("from 11 to 3 on the pier audit", 240),
        ("8-12 sketching the pier", 240),
        ("12 to 2, invoices", 120),
        ("then 1-4", 180),
        ("pier audit 12:30 to 1:15", 45),
    ],
    ids=[
        "minutes",
        "one with minutes",
        "whole hours",
        "to midday",
        "from midday",
        "an afternoon",
        "within one",
    ],
)
def test_minutes_stated_times_without_am_or_pm_are_read_as_one_working_day(quote: str, minutes: int) -> None:
    assert minutes_stated(quote) == minutes


@pytest.mark.parametrize(
    ("quote", "minutes"),
    [
        ("pier audit 9am-1pm", 240),
        ("2.15 pm to 5 p.m. on invoices", 165),
        ("11:30AM - 12:15PM invoices", 45),
        ("8am to noon on the pier audit", 240),
        ("midday-3pm, invoices", 180),
        ("12am-3am, night survey", 180),
        ("09:00-5pm pier audit", 480),
    ],
    ids=[
        "across midday",
        "with dots",
        "capitals",
        "to noon",
        "from midday",
        "12am is midnight",
        "two styles",
    ],
)
def test_minutes_stated_times_with_am_or_pm_give_the_time_between(quote: str, minutes: int) -> None:
    assert minutes_stated(quote) == minutes


@pytest.mark.parametrize(
    ("quote", "minutes"),
    [
        ("pier audit 9-1pm", 240),
        ("pier audit 2-4:30pm", 150),
        ("pier audit 10am-3", 300),
        ("pier audit 1pm-4", 180),
        ("noon to 2 on invoices", 120),
        ("8pm to 12, night survey", 240),
        ("9-12pm on invoices", 180),
    ],
    ids=["other half", "same half", "to the other", "to the same", "from noon", "to midnight", "to 12pm"],
)
def test_minutes_stated_one_am_or_pm_gives_the_only_range_under_twelve_hours(
    quote: str, minutes: int
) -> None:
    assert minutes_stated(quote) == minutes


@pytest.mark.parametrize(
    "quote",
    ["9:00-10:15 marking up drawings", "9-10:15 Mayfield survey", "Pier audit 9:00-10:15 in room 4"],
    ids=["a word that starts like a month", "a name that starts like a month", "a room after it"],
)
def test_minutes_stated_a_range_with_a_colon_is_read_before_any_words(quote: str) -> None:
    assert minutes_stated(quote) == 75


@pytest.mark.parametrize(
    ("quote", "minutes"),
    [("0915-1200 Pier audit", 165), ("invoices, 1230 to 1400", 90), ("8.45-10.30, pier audit", 105)],
    ids=["four digits", "four digits with to", "dots"],
)
def test_minutes_stated_times_without_a_colon_are_read_where_nothing_else_fits(
    quote: str, minutes: int
) -> None:
    assert minutes_stated(quote) == minutes


# ---------- a range that may mean something else, so it is not read ----------


@pytest.mark.parametrize(
    "quote",
    [
        "10pm-2am, night survey",
        "10pm-2, night survey",
        "10-1am, night survey",
        "22:00-02:00, night survey",
        "9-12am on invoices",
        "9 to 9 on invoices",
        "09:00-5:00 on invoices",
        "6am-6pm on invoices",
        "1:00-14:00 on invoices",
        "13pm-3pm on invoices",
        "9:75-10:30 on invoices",
        "25:00-26:00 on invoices",
    ],
    ids=[
        "over midnight",
        "over midnight, one half named",
        "over midnight, the other named",
        "over midnight, 24 hours",
        "12am for noon",
        "no time or twelve hours",
        "two styles that do not fit",
        "twelve hours",
        "more than twelve hours",
        "13pm",
        "75 minutes",
        "25 o'clock",
    ],
)
def test_minutes_stated_times_that_give_no_one_length_give_none(quote: str) -> None:
    assert minutes_stated(quote) is None


@pytest.mark.parametrize(
    "quote",
    [
        "pier audit 2-3 hours",
        "pier audit, 2 to 3 hrs",
        "PIER AUDIT, 2-3 HOURS",
        "pier audit, 2:30-3 hours",
        "invoices, 9 to 10 min",
        "pier audit, 13 to 15 July",
        "pier audit, 13 to 15",
        "pier audit, 9 to 12 Jul",
        "pier audit, July 9 to 12",
        "2031-07-08 to 2031-07-11, pier audit",
        "2031-07-08, pier audit",
        "8/7-11/7, pier audit",
        "13.07-17.07, pier audit",
        "pier audit, 7.8.-11.8.",
        "pier audit v9-12",
        "pier audit, ticket PA-9-12",
        "pier audit, ticket 4-7",
        "pier audit, release 2.15 to 2.40",
        "pier audit, release 1.9-1.12",
        "sections 2 to 4 of the pier audit",
        "pier audit (2-4)",
        "Tue 7 - 9:00 stand-up",
        "task 3 - 5:30pm call",
        "9:00 - 3 interviews",
        "8-10 drawings of the pier",
        "8 to 10 people at the pier audit",
        "invoices worth £9-12",
        "invoices worth 10-12%",
        "called the 9-10-3 line",
        "1-1 with Kim about the pier audit",
        "called at 5 to 3 about the pier audit",
        "invoices from 9:00\n- 12:00 call",
        "pier audit, 2027-2032",
        "1200-1500 words of the pier audit",
        "ticket 1204-1216 on invoices",
        "900-1200, invoices",
    ],
    ids=[
        "hours",
        "hrs",
        "hours in capitals",
        "hours and minutes to hours",
        "minutes",
        "days before a month",
        "days",
        "small days before a month",
        "days after a month",
        "ISO dates",
        "one ISO date",
        "dates with a stroke",
        "dates with a dot",
        "dates that end in a dot",
        "version",
        "ticket with letters",
        "ticket",
        "version with a dot",
        "version with two dots",
        "sections",
        "a number in brackets",
        "a day before a time",
        "a task before a time",
        "a time before a count",
        "a count of things",
        "a count of people",
        "money",
        "percent",
        "three numbers",
        "a meeting of two",
        "a time in words",
        "two lines",
        "years",
        "a count with four digits",
        "a ticket with four digits",
        "three digits",
    ],
)
def test_minutes_stated_what_only_looks_like_a_clock_range_gives_none(quote: str) -> None:
    assert minutes_stated(quote) is None


@pytest.mark.parametrize(
    "quote",
    [
        "9:00-12:00 and 13:00-15:00, pier audit",
        "9-12 and 1-4 on the pier audit",
        "9-12 and 13-15 July, survey",
    ],
    ids=["two ranges", "two ranges of whole hours", "a range beside days"],
)
def test_minutes_stated_two_ranges_give_none(quote: str) -> None:
    assert minutes_stated(quote) is None


def test_minutes_stated_a_date_before_a_range_is_left_out() -> None:
    assert minutes_stated("Tue 7 - 9:00 to 12:00 pier audit") == 180


# ---------- a stated length beside a range ----------


@pytest.mark.parametrize(
    ("quote", "minutes"),
    [("9-5 on the pier audit, 7.5h", 450), ("9 to 5 with an hour for lunch", 60), ("9-12 (3h)", 180)],
    ids=["less than the range", "a break", "the same"],
)
def test_minutes_stated_a_stated_length_is_read_before_a_range(quote: str, minutes: int) -> None:
    """As before D-72. For the break a reader says 420, so code disagrees and the second reader is asked."""
    assert minutes_stated(quote) == minutes


# ---------- the words around the quote ----------


@pytest.mark.parametrize(
    ("quote", "source"),
    [
        ("2 to 4", "Drew sections 2 to 4 of the pier audit."),
        ("9 to 12", "Pier audit, 9 to 12 July."),
        ("1-4", "Pier audit, ticket 11-4."),
        ("2:30-4", "Pier audit 2:30-4:15."),
        ("9-12", "Pier audit, 9-12. The report is in folder 9-12."),
        ("Pier audit 9 to 5", "Pier audit 9 to 5 with an hour for lunch"),
        ("Pier audit 9:00-17:00", "Pier audit 9:00-17:00, minus the dentist"),
        ("9:00-17:00 on the audit", "9:00-17:00 on the audit. Break was 45 min."),
        ("9:00-17:00 on the audit", "9:00-17:00 on the audit with a 45 min walk"),
        ("9:00-17:00 on the audit", "9:00-17:00 on the audit with a 1.5 hour walk"),
        ("9:00-17:00 on the audit", "9:00-17:00 on the audit, 2 hours of it on invoices"),
        ("9:00-17:00 on the audit", "9:00-17:00 on the audit, including 2 hours on invoices"),
        ("from 2pm to 3pm", "Moved the audit call from 2pm to 3pm"),
    ],
    ids=[
        "sections",
        "days",
        "a longer number before",
        "a longer number after",
        "words that stand there twice",
        "a break in the same sentence",
        "time taken out",
        "a break in the next sentence",
        "with an amount",
        "with an amount with a dot",
        "a part of it",
        "a part it includes",
        "a moved meeting",
    ],
)
def test_minutes_stated_a_quote_that_leaves_out_what_changes_its_range_gives_none(
    quote: str, source: str
) -> None:
    assert minutes_stated(quote, source) is None


@pytest.mark.parametrize(
    ("quote", "source"),
    [
        ("1 to 4", "Pier audit from 9 to 12:30 and 1 to 4, then an hour of email"),
        ("Pier audit 1:30pm-4:30pm", "Pier audit 1:30pm-4:30pm. Then an hour of email."),
        ("Pier audit 1 p.m. to 4 p.m", "Pier audit 1 p.m. to 4 p.m. Then an hour of email."),
    ],
    ids=["beside another range", "before a full stop", "without the last dot of p.m."],
)
def test_minutes_stated_a_quote_of_a_range_is_read_in_its_source(quote: str, source: str) -> None:
    assert minutes_stated(quote, source) == 180
