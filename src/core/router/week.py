"""Which week an employee means (ARCHITECTURE.md §4.2). The model copies the words; code finds the Monday."""

import re
from collections.abc import Iterator
from datetime import date, timedelta
from typing import Literal

WeekKind = Literal["this", "last", "before_last", "dated"]
_WEEKS_BACK = {"this": 0, "last": 1, "before_last": 2}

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


def monday_of(words: str, kind: WeekKind, said_on: date) -> date | None:
    """The Monday, or None when the words fit no week or more than one."""
    if kind == "dated":
        return next((_monday(day) for day in _days(words.lower(), said_on)), None)
    return _monday(said_on) - timedelta(weeks=_WEEKS_BACK[kind])


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _days(words: str, said_on: date) -> Iterator[date]:
    """Every day the words can be read as."""
    for year, month, day in _ISO.findall(words):
        yield from _day(day, int(month), year, said_on)
    for first, second, year in _SLASHED.findall(
        words
    ):  # written day first in some places, month first in others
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
