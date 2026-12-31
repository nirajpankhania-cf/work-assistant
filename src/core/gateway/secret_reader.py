"""M9: a model names the secrets the patterns miss, and code decides what is cut (ARCHITECTURE.md §5.4).

The model gives quotes. Only what stands in the text is cut, and never a value that work depends on. Nothing
calls this yet.
"""

import json
import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from itertools import chain
from typing import NoReturn

from pydantic import Field

from core.contracts import ContractError, Count, Shape, Text
from core.gateway.airlock import WITHHELD
from core.gateway.secret_scan import Span
from core.ports.model import ModelCall, ModelFailure, ModelPort

_DAY, _MONTH = r"(?:0?[1-9]|[12]\d|3[01])", r"(?:0?[1-9]|1[0-2])"
_NTH = rf"{_DAY}(?:st|nd|rd|th)?"
# Whole names and their usual short forms, so that "sunflower" and "marble 42" are no date.
_MONTH_NAME = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?"
    r"|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)
_WEEKDAY = r"(?:(?:mon|tues|wednes|thurs|fri|satur|sun)days?|mon|tues?|weds?|thu(?:rs?)?|fri|sat|sun)"
# What work depends on, so no model may have it cut. 12-24-36 opens a padlock, so it is no date here.
# Parts in capitals only, one of them with a number: wren-wolf-42 and WREN-WOLF-MOSS are passwords.
_PART = r"(?:[A-Z]+|[A-Z]{0,3}\d{1,8})"
_ID = rf"(?=[A-Z][A-Z-]*\d){_PART}(?:-{_PART})+"
_WORK_VALUE = "|".join(
    (
        rf"\d{{4}}-{_MONTH}-{_DAY}",
        rf"{_DAY}[/.]{_DAY}[/.](?:\d{{4}}|\d{{2}})",
        rf"{_DAY}-{_DAY}-\d{{4}}",
        rf"{_NTH}\s+{_MONTH_NAME}(?:\s+\d{{4}})?",
        rf"{_MONTH_NAME}\s+{_NTH}(?:,?\s+\d{{4}})?",
        _WEEKDAY,
        r"\d{1,2}[:.]\d{2}(?:\s?[ap]\.?m\.?)?",
        r"\d{1,2}\s?[ap]\.?m\.?",
        r"\d{1,3}(?:\.\d+)?\s?(?:h|hrs?|hours?|m|mins?|minutes?|days?|%)",
        r"[$\u20ac\u00a3]\s?\d[\d,]{0,11}(?:\.\d+)?",
        r"\d[\d,]{0,11}(?:\.\d+)?\s?(?:USD|EUR|GBP)",
    )
)
# A value ends at a space or a bracket. It ends at a mark only if the word does: "2 days!left" is a password.
_GAP = r"\s()\[\]{}<>\u201c\u201d\u2018"
_MARKS = r"[.,;:!?\u2026\"'\u2019\u2013\u2014-]*+"
_KEPT = re.compile(
    rf"(?<![^{_GAP}]){_MARKS}(?P<kept>(?:{_ID}|(?i:{_WORK_VALUE}))(?:['\u2019]s)?)(?={_MARKS}(?:[{_GAP}]|$))"
)
_NO_BLANK_ENDS = re.compile(r"\S(?:.*\S)?", re.S)


# The shape M9 answers in. A docstring would be sent to the model as part of the schema.
class Cut(Shape):
    text: Count
    quote: Text = Field(repr=False)


class Cuts(Shape):
    secrets: tuple[Cut, ...]


@dataclass(frozen=True, slots=True)
class TextReading:
    """What to cut from one text. One that was not read may hold a secret still, even past its spans."""

    spans: tuple[Span, ...]
    was_read: bool


class SecretReader:
    """M9 for one task, in memory only. It holds the task's texts, so two tasks never share one."""

    __slots__ = ("_answers", "_models")

    def __init__(self, models: ModelPort) -> None:
        self._models = models
        self._answers: dict[str, tuple[Cut, ...]] = {}  # the valid ones, by text

    def read(self, texts: Sequence[str], names: Collection[str]) -> tuple[TextReading, ...]:
        """One reading for each text, in order. `names`: known names, which are kept in any capitals."""
        readings = {text: self._read(text, names) for text in dict.fromkeys(texts)}
        return tuple(readings[text] for text in texts)

    def _read(self, text: str, names: Collection[str]) -> TextReading:
        found = self._answers.get(text)
        if found is None:
            found = self._ask(text) if any(map(str.isalnum, text.replace(WITHHELD, ""))) else ()
        if found is None:
            return TextReading((), was_read=False)
        reading = _judged(found, text, names)
        if reading.was_read:
            self._answers[text] = found
        return reading

    def _ask(self, text: str) -> tuple[Cut, ...] | None:
        # One text in each call: measured, an odd text in the same call moved what was cut in another.
        given = json.dumps([{"number": 1, "text": text}], ensure_ascii=False, indent=1)
        try:
            call = ModelCall(call_id="M9", role="reader.mid", prompt_version="v1", input=given)
            return self._models.ask(call, Cuts).output.secrets
        except (ModelFailure, ContractError):
            return None

    def __repr__(self) -> str:
        return f"<SecretReader: {len(self._answers)} read>"

    def __reduce__(self) -> NoReturn:
        raise TypeError("what the secret reader holds is never saved")


def _judged(found: tuple[Cut, ...], text: str, names: Collection[str]) -> TextReading:
    if not found:
        return TextReading((), was_read=True)
    placed = {cut.quote.strip(): _places(cut.quote.strip(), text) for cut in found}
    is_valid = all(placed.values()) and all(cut.text == 1 for cut in found)
    named = [span for quote, spans in placed.items() if not _is_short_for(quote, names) for span in spans]
    return TextReading(_without(named, _kept(text, names), text), is_valid)


def _places(quote: str, text: str) -> list[Span]:
    """Where the quote stands in the text as whole words, letter for letter."""
    if not quote:
        return []
    return [found.span() for found in re.finditer(rf"(?<!\w){re.escape(quote)}(?!\w)", text)]


def _is_short_for(quote: str, names: Collection[str]) -> bool:
    """Whether its words stand in a row inside one known name. Nobody shortens a name to a number."""
    said = f" {' '.join(quote.casefold().split())} "
    return any(map(str.isalpha, quote)) and any(
        said in f" {' '.join(name.casefold().split())} " for name in names
    )


def _kept(text: str, names: Collection[str]) -> list[Span]:
    marks = re.finditer(re.escape(WITHHELD), text)
    whole = [r"\s+".join(map(re.escape, name.split())) for name in names]
    found = [re.finditer(rf"(?<![\w-]){name}(?![\w-])", text, re.I) for name in whole if name]
    values = [value.span("kept") for value in _KEPT.finditer(text)]
    return values + [each.span() for each in (*marks, *chain.from_iterable(found))]


def _without(spans: list[Span], kept: list[Span], text: str) -> tuple[Span, ...]:
    """What the spans cover and `kept` does not, in order. Marks alone beside a kept value are no secret."""
    gone = {at for start, end in spans for at in range(start, end)}
    gone -= {at for start, end in kept for at in range(start, end)}
    runs = re.finditer("x+", "".join("x" if at in gone else " " for at in range(len(text))))
    trimmed = [run.span() for each in runs if (run := _NO_BLANK_ENDS.search(text, *each.span()))]
    return tuple(run for run in trimmed if any(map(str.isalnum, text[slice(*run)])) or run in spans)
