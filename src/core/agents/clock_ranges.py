"""An amount of work stated as a clock range, such as "9:00 to 12:30" (ARCHITECTURE.md §2.2, D-72)."""

import re
from dataclasses import dataclass

_DASH = r"\N{EN DASH}\N{EM DASH}-"
_TO = rf"[^\S\n]*(?:[{_DASH}]|\b(?:to|till|until)\b)[^\S\n]*"
_TIME = r"(?:\d{4}|\d{1,2}(?:[:.]\d{2})?(?:[^\S\n]?[ap]\.?m\b)?|noon|midday)"
# A digit, a letter or a sign that touches it makes it a date, a version, an ID or a price.
_RANGE = re.compile(
    rf"(?<![\w.:/#$£€-])(?P<start>{_TIME})(?:(?<=\.m)\.)?(?P<to>{_TO})(?P<end>{_TIME})(?![\w:/%-]|\.\d|{_TO}\d)",
    re.IGNORECASE,
)
# Only a colon, am, pm or a word for midday shows that a number is a time. Without one, the words around the
# range must leave room for nothing else: "sections 2 to 4", "8 to 10 drawings" and "9 to 12 July" do not.
_A_TIME = re.compile(r":|[ap]\.?m|noon|midday", re.IGNORECASE)
_MONTH = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?"
    r"|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)
_BEFORE = re.compile(rf"(?:^|[\n,:;|+&{_DASH}]|\b(?:from|and|then))[^\S\n]*\Z", re.IGNORECASE)
_AFTER = re.compile(
    rf"[^\S\n]*(?:\Z|[\n,;:.)(|+&{_DASH}]|(?:on|for|and|then)\b|[a-z]+ing\b|(?!(?i:{_MONTH})\b)[A-Z])"
)
_UNIT = re.compile(r"\s*(?:hours?|hrs?|h|minutes?|mins?|m)\b", re.IGNORECASE)
# Anywhere in the source: time that was not worked, was moved, or is counted again as other work.
_NOT_ALL_WORKED = re.compile(
    r"\b(?:lunch|breaks?|minus|less|off|except|excluding|without|interrupted|moved|rescheduled|postponed"
    r"|includ\w+|incl|of\s+(?:it|that|this|which|those|these))\b"
    r"|\bwith\b(?:[^.;\n]|\.\d){0,25}?(?:\d\s*[hm]|\b(?:hours?|hrs?|minutes?|mins?))\b",
    re.IGNORECASE,
)
_PARTS = re.compile(r"(?P<hour>\d{1,2})(?:[:.]?(?P<minute>\d{2}))?\s?(?P<half>[ap])?", re.IGNORECASE)
_HALF_DAY = 12 * 60


@dataclass(frozen=True)
class _Time:
    minute: int  # of the day, as written
    clock: str | None  # "24h", "half" for am, pm or noon, and None for "9" or "9:30", which say neither


def minutes_between_times(quote: str, source: str) -> int | None:
    """The length of the one clock range in the quote. None when it may mean anything else.

    None costs a second reading. A range read wrongly would confirm a wrong amount.
    """
    if source.count(quote) != 1 or _NOT_ALL_WORKED.search(source):
        return None
    first = source.index(quote)
    last = first + len(quote)
    found = [each for each in _RANGE.finditer(source) if first <= each.start() and each.end() <= last]
    if len(found) != 1 or not _is_of_times(found[0]):
        return None
    start, end = _time(found[0]["start"]), _time(found[0]["end"])
    return _between(start, end) if start and end else None


def _is_of_times(found: re.Match[str]) -> bool:
    before, after = found.string[: found.start()], found.string[found.end() :]
    if _UNIT.match(after):
        return False
    shown = [bool(_A_TIME.search(found[side])) for side in ("start", "end")]
    # A spaced dash also parts two things: "task 3 - 5:30 call". There, one time shows nothing for the other.
    parted = bool(re.fullmatch(rf"\s+[{_DASH}]\s+", found["to"]))
    if all(shown) or (any(shown) and not parted):
        return True
    return bool(_BEFORE.search(before) and _AFTER.match(after))


def _time(words: str) -> _Time | None:
    parts = _PARTS.match(words)
    if parts is None:
        return _Time(_HALF_DAY, "half")
    hour, minute = int(parts["hour"]), int(parts["minute"] or 0)
    if hour > 23 or minute > 59 or (parts["half"] and not 1 <= hour <= 12):
        return None
    if re.match(r"(?:19|20)\d\d", words):
        return None  # "2027" may be a year
    if parts["minute"] is None and (hour > 12 or words.startswith("0")):
        return None  # "13 to 15" may be days
    if "." in words and not parts["half"] and 1 <= minute <= 12:
        return None  # "13.07" may be a date
    if parts["half"]:
        return _Time(hour % 12 * 60 + minute + _HALF_DAY * (parts["half"].lower() == "p"), "half")
    return _Time(hour * 60 + minute, "24h" if hour > 12 or words.startswith("0") else None)


def _between(start: _Time, end: _Time) -> int | None:
    """None unless the range lies in one day and is shorter than twelve hours.

    A time that does not say which half of the day it is in then has one half left to be in.
    """
    length = end.minute - start.minute
    clocks = (start.clock, end.clock)
    if None in clocks and "24h" not in clocks:
        length %= _HALF_DAY
        over_midnight = (start.clock and start.minute + length > 2 * _HALF_DAY) or (
            end.clock and end.minute < length
        )
        if over_midnight:
            return None
    return length if 0 < length < _HALF_DAY else None
