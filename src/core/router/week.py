"""Which week an employee means (ARCHITECTURE.md §4.2). The model copies the words; code finds the Monday."""

from datetime import date, timedelta
from typing import Literal

WeekKind = Literal["this", "last", "before_last", "dated"]
_WEEKS_BACK = {"this": 0, "last": 1, "before_last": 2}


def monday_of(words: str, kind: WeekKind, said_on: date) -> date | None:
    """The Monday, or None when the words fit no week or more than one."""
    if kind == "dated":
        return None
    return _monday(said_on) - timedelta(weeks=_WEEKS_BACK[kind])


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())
