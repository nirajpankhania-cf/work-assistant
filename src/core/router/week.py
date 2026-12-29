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

_WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_WEEKDAY = (
    r"(?P<weekday>mon(?:day)?|tue(?:s(?:day)?)?|wed(?:s|nesday)?|thu(?:r(?:s(?:day)?)?)?|fri(?:day)?"
    r"|sat(?:urday)?|sun(?:day)?)\b"
)
_STARTS = r"start(?:s|ed|ing)?|beg(?:ins?|an|inning)|commenc(?:es?|ed|ing)"
# "the week of Monday the Nth", and nothing in between: "the week before Monday the Nth" is another week.
_WEEK_OF_A_DAY = re.compile(
    r"\b(?:(?:week|wk)\s+of|w/[cb]|(?:week|wk|the\s+one),?\s+(?:(?:that|which)\s+)?"
    rf"(?:{_STARTS}|(?P<ends>end(?:s|ed|ing)?))(?:\s+on)?)"
    rf"\s+{_WEEKDAY},?\s+(?:the\s+(?P<day>\d{{1,2}}){_TH}|(?P<ordinal>\d{{1,2}})(?:st|nd|rd|th))\b"
)
_ANY_WEEK = re.compile(r"\b(?:(?P<which>this|last)\s+)?(?:week|wk)s?\b")
_NUMBER = re.compile(r"\d+")
# Any of these, anywhere in the message, may point away from the week that the day names.
_DOUBT = re.compile(
    r"\b(?:before|after|follow\w*|previous\w*|prior|preced\w*|next|earlier|later|since|until|till|between"
    r"|up\s+to|onwards?|not|no|never|\w+n['\u2019]t|(?:do|did|is|was|has|have)nt|except\w*|exclud\w*|without"
    r"|skip\w*|ignor\w*|forget|but|instead|rather|other|another|each|every|both"
    r"|current|last(?!\s+(?:week|wk))|same|like|copy|plus"
    r"|already|was|were|sent|did|done|went|filed|finished|signed|approved|rejected|paid|is\s+in"
    r"|(?:i|you|we|they|ve|have|has|had|is|been)\s+submitted"
    r"|ago|months?|years?|quarters?|fortnights?|withheld"
    r"|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|eleventh|twelfth|\w+teenth|twentieth|thirtieth"
    rf"|{_MONTH})\b"
)

# Another day could mean either of two weeks: "ending Monday the Nth", "the week of Sunday the Nth".
_STARTS_ON, _ENDS_ON = range(5), range(4, 7)
_ENDS, _SATURDAY = re.compile(r"\b(?:end\w*|to|until)\b"), 5


def monday_of(words: str, kind: WeekKind, said_on: date, message: str = "") -> date | None:
    """The Monday, or None when the words fit no week or more than one.

    The message is read only for a dated week whose words hold a day with no month. It never chooses the week.
    """
    text = words.lower()
    mondays = {monday for day in _days(text, said_on) for monday in _weeks_of(day, text)}
    if kind != "dated":
        mondays.add(_weeks_ago(kind, said_on))
    elif not mondays and _NUMBER.search(text):
        return _week_with_no_month(message.lower(), said_on)
    return mondays.pop() if len(mondays) == 1 else None


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _weeks_ago(kind: str, said_on: date) -> date:
    return _monday(said_on) - timedelta(weeks=_WEEKS_BACK[kind])


def _weeks_of(day: date, text: str) -> tuple[date, ...]:
    """A weekend can start a week as well as end one, so it counts for both unless the words say it ends."""
    monday = _monday(day)
    if day.weekday() < _SATURDAY or _ENDS.search(text):
        return (monday,)
    return (monday, monday + timedelta(weeks=1))


def _week_with_no_month(message: str, said_on: date) -> date | None:
    """The week of "Monday the Nth", when it has begun and nothing in the message is in doubt.

    The copied words may be cut short, so the whole message has to be free of another number, a word of doubt
    and another week.
    """
    found = _WEEK_OF_A_DAY.search(message)
    if found is None or len(_NUMBER.findall(message)) != 1 or _DOUBT.search(message):
        return None
    mondays = _mondays_near(found, said_on)
    if len(mondays) != 1 or mondays[0] > said_on or _names_another_week(message, found, mondays[0], said_on):
        return None
    return mondays[0]


def _mondays_near(found: re.Match[str], said_on: date) -> list[date]:
    """One for each month that has this day on this weekday: the month before, this month and the next one."""
    this_month = said_on.year * 12 + said_on.month - 1
    months = (divmod(this_month + away, 12) for away in (-1, 0, 1))
    number, weekday = found["day"] or found["ordinal"], _WEEKDAYS.index(found["weekday"][:3])
    if weekday not in (_ENDS_ON if found["ends"] else _STARTS_ON):
        return []
    days = [day for year, month in months for day in _day(number, month + 1, str(year), said_on)]
    return [_monday(day) for day in days if day.weekday() == weekday]


def _names_another_week(message: str, found: re.Match[str], monday: date, said_on: date) -> bool:
    """Whether the word "week" stands outside the phrase, or a "last week" counts back to another Monday."""
    for week in _ANY_WEEK.finditer(message):
        if week["which"]:
            if _weeks_ago(week["which"], said_on) != monday:
                return True
        elif week.start() not in range(*found.span()):
            return True
    return False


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
