"""Which week an employee means (ARCHITECTURE.md §4.2). The model copies the words; code finds the Monday."""

import re
from collections.abc import Iterator
from datetime import date, timedelta
from typing import Literal

WeekKind = Literal["this", "last", "before_last", "dated"]
_WEEKS_BACK = {"next": -1, "this": 0, "last": 1, "before_last": 2}
_RELATIVE = re.compile(r"\b(?P<which>next|this|last) week\b|\bweek before last\b")

_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_MONTH = (
    r"(?P<month>jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?"
    r"|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b"
)
_TH, _TO, _YEAR = r"(?:st|nd|rd|th)?", r"\s*(?:-|\u2013|to|until)\s*", r"(?:,?\s+(?P<year>\d{4}))?"
_NAMED = (
    re.compile(
        rf"(?:\b(?P<other>\d{{1,2}}){_TH}{_TO})?\b(?P<day>\d{{1,2}}){_TH}(?:\s+of)?\s+{_MONTH}{_YEAR}"
    ),
    re.compile(rf"\b{_MONTH}\s+(?P<day>\d{{1,2}}){_TH}\b(?:{_TO}(?P<other>\d{{1,2}}){_TH}\b)?{_YEAR}"),
)
_ISO = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")
_SLASHED = re.compile(r"(?<![\d/.])(\d{1,2})[/.](\d{1,2})(?:[/.](\d{4}))?(?![\d/])")
_WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_WEEKDAY = (
    r"\b(?P<weekday>mon(?:day)?|tue(?:s(?:day)?)?|wed(?:s|nesday)?|thu(?:r(?:s(?:day)?)?)?|fri(?:day)?"
    r"|sat(?:urday)?|sun(?:day)?)\b"
)
# "the one starting", "week of", "w/c": the day after it names a week.
_NAMES_A_WEEK = (
    r"(?P<week>\b(?:week|one|w/c|w/b)[\s,(]+"
    r"(?:(?:that|which|is|start\w*|beg[ai]n\w*|commenc\w*|end\w*|of|from|on|the)\s+)*)"
)
# A bare number is a day only after its weekday: "week 13" and "8 hours" name no day.
_NO_MONTH = re.compile(
    rf"{_NAMES_A_WEEK}?(?:{_WEEKDAY}[\s,.]+(?:the\s+)?(?P<day>\d{{1,2}}){_TH}"
    r"|\b(?P<ordinal>\d{1,2})(?:st|nd|rd|th))\b(?![:/.]\d)"
)

_ENDS, _SATURDAY = re.compile(r"\b(?:end\w*|to|until)\b"), 5


def monday_of(words: str, kind: WeekKind, said_on: date, message: str = "") -> date | None:
    """The Monday, or None when the words fit no week or more than one.

    The message counts only when the words give no day with its month. "Monday the 13th" leaves the month to
    the rest of what the employee said, and the model may copy "last week" and leave out the day.
    """
    text, said = words.lower(), message.lower()
    weeks = [{monday} for day in _days(text, said_on) for monday in _weeks_of(day, text)]
    no_month = [] if weeks else [*_weeks_with_no_month(text, said_on), *_weeks_named_in(said, said_on)]
    if kind != "dated":
        weeks.append({_weeks_ago(kind, said_on)})
    elif no_month:
        relative = (found["which"] or "before_last" for found in _RELATIVE.finditer(said))
        weeks += [{_weeks_ago(which, said_on)} for which in relative]
    weeks += no_month
    mondays = set[date].intersection(*weeks) if weeks else set[date]()
    if len(mondays) != 1:
        return None
    monday = mondays.pop()
    return None if no_month and monday > said_on else monday  # nobody has worked a week to come


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _weeks_ago(which: str, said_on: date) -> date:
    return _monday(said_on) - timedelta(weeks=_WEEKS_BACK[which])


def _weeks_of(day: date, text: str) -> tuple[date, ...]:
    """A weekend can start a week as well as end one, so it counts for both unless the words say it ends."""
    monday = _monday(day)
    if day.weekday() < _SATURDAY or _ENDS.search(text):
        return (monday,)
    return (monday, monday + timedelta(weeks=1))


def _weeks_with_no_month(words: str, said_on: date) -> list[set[date]]:
    return [_weeks_with(found, words, said_on) for found in _days_with_no_month(words)]


def _weeks_named_in(message: str, said_on: date) -> list[set[date]]:
    """Only a day that names a week: "I need it by Friday the 24th" says nothing about which week."""
    return [_weeks_with(found, found[0], said_on) for found in _days_with_no_month(message) if found["week"]]


def _days_with_no_month(text: str) -> Iterator[re.Match[str]]:
    for pattern in (_ISO, _SLASHED, *_NAMED):  # a day whose month is named is read above, or is no date
        text = pattern.sub("|", text)
    return _NO_MONTH.finditer(text)


def _weeks_with(found: re.Match[str], text: str, said_on: date) -> set[date]:
    """The weeks that hold this day, in the month before, this month and the next one."""
    this_month = said_on.year * 12 + said_on.month - 1
    months = (divmod(this_month + away, 12) for away in (-1, 0, 1))
    number, weekday = found["day"] or found["ordinal"], found["weekday"]
    days = [day for year, month in months for day in _day(number, month + 1, str(year), said_on)]
    fit = [day for day in days if weekday is None or day.weekday() == _WEEKDAYS.index(weekday[:3])]
    return {monday for day in fit for monday in _weeks_of(day, text)}


def _days(words: str, said_on: date) -> Iterator[date]:
    """Every day the words can be read as."""
    for year, month, day in _ISO.findall(words):
        yield from _day(day, int(month), year, said_on)
    for first, second, year in _SLASHED.findall(words):  # day first or month first
        yield from _day(first, int(second), year, said_on)
        yield from _day(second, int(first), year, said_on)
    for pattern in _NAMED:
        for found in pattern.finditer(words):
            month = _MONTHS.index(found["month"][:3]) + 1
            for day in filter(None, (found["day"], found["other"])):
                yield from _day(day, month, found["year"], said_on)


def _day(day: str, month: int, year: str | None, said_on: date) -> Iterator[date]:
    years = [int(year)] if year else [said_on.year - 1, said_on.year, said_on.year + 1]
    possible = []
    for each in years:
        try:
            possible.append(date(each, month, int(day)))
        except ValueError:  # no such day in that year
            continue
    if possible:
        yield min(possible, key=lambda found: abs(found - said_on))
