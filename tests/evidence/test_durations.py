"""The duration parser that rereads a quote (ARCHITECTURE.md §2.2, the span rule)."""

import pytest

from core.agents.evidence import minutes_stated

# ---------- minutes_stated ----------


def test_minutes_stated_decimal_hours_gives_minutes() -> None:
    assert minutes_stated("6.5h on the harbour survey") == 390


def test_minutes_stated_whole_minutes_gives_them() -> None:
    assert minutes_stated("390 min on the harbour survey") == 390


def test_minutes_stated_hours_as_a_word_gives_minutes() -> None:
    assert minutes_stated("2 hours of filing") == 120


def test_minutes_stated_hours_then_bare_minutes_adds_them() -> None:
    assert minutes_stated("1h30 on the survey") == 90


def test_minutes_stated_no_duration_gives_none() -> None:
    assert minutes_stated("worked on the harbour survey at 10:00") is None


def test_minutes_stated_two_durations_gives_none() -> None:
    assert minutes_stated("6h on the survey; 2 hours of filing") is None


def test_minutes_stated_hours_as_a_number_word_gives_minutes() -> None:
    assert minutes_stated("Two hours of filing") == 120


def test_minutes_stated_an_hour_and_a_half_gives_ninety() -> None:
    assert minutes_stated("an hour and a half on the survey") == 90


def test_minutes_stated_half_an_hour_gives_thirty() -> None:
    assert minutes_stated("half an hour of filing") == 30


def test_minutes_stated_a_number_and_a_half_hours_adds_the_half() -> None:
    assert minutes_stated("two and a half hours of filing") == 150


def test_minutes_stated_a_fraction_of_a_minute_gives_none() -> None:
    assert minutes_stated("0.33h of filing") is None


def test_minutes_stated_a_time_of_day_is_not_a_duration() -> None:
    assert minutes_stated("back at 9 am for 2 hours") == 120


def test_minutes_stated_hours_then_minutes_with_units_adds_them() -> None:
    assert minutes_stated("1 hour and 30 minutes on the survey") == 90


def test_minutes_stated_another_hour_counts_as_one_hour() -> None:
    assert minutes_stated("filing took another hour and a half") == 90


@pytest.mark.parametrize(
    "quote",
    ["harbour survey 1 hr 30", "Harbour survey, 1 hr 30.", "1 hr 30 on the survey", "1h 30 - survey"],
    ids=["at the end", "before a full stop", "before on", "before a dash"],
)
def test_minutes_stated_spaced_minutes_without_a_unit_are_added(quote: str) -> None:
    assert minutes_stated(quote) == 90


@pytest.mark.parametrize(
    "quote",
    ["survey 2h 15 Jul", "2 hours 30 drawings", "2h 10:30 survey", "2 hrs 10.30 start", "2h 15/07"],
    ids=["date", "count", "clock time", "clock time with a dot", "date in digits"],
)
def test_minutes_stated_a_number_that_is_not_minutes_is_left_out(quote: str) -> None:
    assert minutes_stated(quote) == 120


@pytest.mark.parametrize(
    ("quote", "minutes"),
    [
        ("2 1/2 hrs on the survey", 150),
        ("3½ hours of filing", 210),
        ("1 and 1/4 hours of filing", 75),
        ("3/4 hour of filing", 45),
        ("½h of filing", 30),
    ],
    ids=["whole and a fraction", "one sign", "with and", "fraction alone", "sign alone"],
)
def test_minutes_stated_fractions_of_an_hour_are_added(quote: str, minutes: int) -> None:
    assert minutes_stated(quote) == minutes


@pytest.mark.parametrize(
    "quote", ["3/8 hours of filing", "2 2/3 hours of filing"], ids=["alone", "after a whole"]
)
def test_minutes_stated_a_fraction_it_does_not_know_gives_none(quote: str) -> None:
    assert minutes_stated(quote) is None


def test_minutes_stated_spaced_minutes_before_a_verb_are_added() -> None:
    assert minutes_stated("2h 30 drawing up the survey") == 150


@pytest.mark.parametrize(
    "quote",
    [
        "2 to 3 hours of filing",
        "2-3 hours of filing",
        "2\N{EN DASH}3 hours of filing",
        "2 - 3 hours of filing",
        "2 or 3 hours of filing",
        "two till three hours of filing",
        "two until three hours of filing",
        "1.5 to 2 hours of filing",
        "1 1/2 to 2 hours of filing",
    ],
    ids=["to", "hyphen", "en dash", "spaced hyphen", "or", "till", "until", "a dot", "a fraction"],
)
def test_minutes_stated_an_amount_between_two_numbers_gives_none(quote: str) -> None:
    assert minutes_stated(quote) is None


@pytest.mark.parametrize(
    "quote",
    ["9:00 - 2 hours of filing", "2031-07-08 - 2 hours of filing", "7/8 - 2 hours of filing"],
    ids=["a time", "an ISO date", "a date with a stroke"],
)
def test_minutes_stated_an_amount_after_a_time_or_a_date_and_a_dash_is_read(quote: str) -> None:
    assert minutes_stated(quote) == 120


@pytest.mark.parametrize(
    "quote",
    ["Between 2 and 3 hours on the audit", "between two and three hours", "between 1.5 and 2 hours"],
    ids=["digits", "words", "a dot"],
)
def test_minutes_stated_between_two_numbers_gives_none(quote: str) -> None:
    assert minutes_stated(quote) is None


def test_minutes_stated_from_one_number_up_to_another_gives_none() -> None:
    assert minutes_stated("from 2 up to 3 hours") is None


@pytest.mark.parametrize(
    "quote",
    ["2 and a half to 3 hours", "between one and a half and two hours"],
    ids=["before to", "after between"],
)
def test_minutes_stated_a_range_from_a_number_and_a_half_gives_none(quote: str) -> None:
    assert minutes_stated(quote) is None


@pytest.mark.parametrize(
    ("quote", "minutes"),
    [("between 9 and 11, 2 hours", 120), ("2 and a half hours", 150), ("an hour and a half", 90)],
    ids=["clock times before it", "and a half before the unit", "and a half after the unit"],
)
def test_minutes_stated_one_amount_beside_the_words_of_a_range_is_read(quote: str, minutes: int) -> None:
    assert minutes_stated(quote) == minutes
