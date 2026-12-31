"""M9: a model names the secrets the patterns miss, and code decides what is cut (ARCHITECTURE.md §5.4).

The model gives quotes. Only what stands in the text is cut, and never a value that work depends on. The
gateway asks it for the Evidence agent and for what the employee says back, after the patterns.
"""

import json
import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from itertools import chain
from typing import Any, NoReturn

from pydantic import Field

from core.contracts import ContractError, Count, Shape, Text
from core.gateway.airlock import WITHHELD, Register, each_text, marked, texts_in
from core.gateway.secret_scan import Span
from core.ports.model import FailureKind, ModelCall, ModelFailure, ModelPort
from core.ports.service import GetRoute

_DAY, _MONTH = r"(?:0?[1-9]|[12]\d|3[01])", r"(?:0?[1-9]|1[0-2])"
_NTH = rf"{_DAY}(?:st|nd|rd|th)?"
# Whole names and their usual short forms, so that "sunflower" and "marble 42" are no date.
_MONTH_NAME = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?"
    r"|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)
_WEEKDAY = r"(?:(?:mon|tues|wednes|thurs|fri|satur|sun)days?|mon|tues?|weds?|thu(?:rs?)?|fri|sat|sun)"
# What work depends on, so no model may have it cut. 12-24-36 opens a padlock, so it is no date here.
_ID = r"[A-Z]{1,6}(?:-[A-Z]{1,6})*-[A-Z]{0,3}\d{1,8}"  # in capitals only: wren-wolf-42 is a password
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
_KEPT = re.compile(rf"(?<![^\s(,;:\"'])(?:{_ID}|(?i:{_WORK_VALUE}))(?=[\s.,;:!?)\"']|$)")
_OF_ONE_TEXT: frozenset[FailureKind] = frozenset({"content_filter", "bad_schema"})
_NO_BLANK_ENDS = re.compile(r"\S(?:.*\S)?", re.S)


# Where the company and the employee's own record say what things are called, and the fields that say it.
_NAMING: frozenset[GetRoute] = frozenset(
    {"/v1/clients", "/v1/projects", "/v1/codes", "/v1/cities", "/v1/resources", "/v1/employees/{id}"}
)
_NAMES = frozenset({"name", "aliases", "city", "home_office", "code"}) | {
    f"{each}_id" for each in ("client", "project", "city", "resource", "employee")
}


def names_in(route: GetRoute, body: object) -> set[str]:
    """The names and IDs in a reply that says what things are called. M9 may never have one cut."""
    names: set[str] = set()
    pending = [body] if route in _NAMING else []
    while pending:
        value = pending.pop()
        if isinstance(value, dict):
            for field, given in value.items():
                if field in _NAMES:
                    names.update(each for each in _listed(given) if isinstance(each, str))
                pending.append(given)
        elif isinstance(value, list):
            pending.extend(value)
    return names


def _listed(value: object) -> list[object]:
    return value if isinstance(value, list) else [value]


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
        found = {text: self._known(text) for text in texts}
        for text in [text for text, answer in found.items() if answer is None]:
            try:
                found[text] = self._ask(text)
            except ContractError:
                continue  # no call can hold this text
            except ModelFailure as failed:
                if failed.kind not in _OF_ONE_TEXT:
                    break  # the readers are down, and each text would wait for them again
        readings = {text: self._judge(text, answer, names) for text, answer in found.items()}
        return tuple(readings[text] for text in texts)

    def cut(self, value: Any, register: Register, names: Collection[str], *, by_employee: bool) -> Any:
        """The value with a marker in place of each secret that M9 finds in its texts. `by_employee`: the
        employee wrote them. A secret of another person's text is not carried into the employee's."""
        texts = texts_in(value)
        readings = dict(zip(texts, self.read(texts, names), strict=True))
        found = [text[slice(*span)] for text, reading in readings.items() for span in reading.spans]
        for secret in found:
            register.add_secret(secret) if by_employee else register.add(secret)
        if found and by_employee:
            register.mark_own_secret()

        def cleaned(text: str) -> str:
            after = marked(text, [*readings[text].spans, *register.secrets_in(text)])
            register.mark_reading(after, was_read=readings[text].was_read)
            return after

        return each_text(value, cleaned)

    def _known(self, text: str) -> tuple[Cut, ...] | None:
        return self._answers.get(text) if any(map(str.isalnum, text.replace(WITHHELD, ""))) else ()

    def _judge(self, text: str, found: tuple[Cut, ...] | None, names: Collection[str]) -> TextReading:
        if found is None:
            return TextReading((), was_read=False)
        reading = _judged(found, text, names)
        if reading.was_read:
            self._answers[text] = found
        return reading

    def _ask(self, text: str) -> tuple[Cut, ...]:
        # One text in each call: measured, an odd text in the same call moved what was cut in another.
        given = json.dumps([{"number": 1, "text": text}], ensure_ascii=False, indent=1)
        call = ModelCall(call_id="M9", role="reader.mid", prompt_version="v1", input=given)
        return self._models.ask(call, Cuts).output.secrets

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
    return [each.span() for each in (*marks, *_KEPT.finditer(text), *chain.from_iterable(found))]


def _without(spans: list[Span], kept: list[Span], text: str) -> tuple[Span, ...]:
    """What the spans cover and `kept` does not, in order, with no blank at an end."""
    gone = {at for start, end in spans for at in range(start, end)}
    gone -= {at for start, end in kept for at in range(start, end)}
    runs = re.finditer("x+", "".join("x" if at in gone else " " for at in range(len(text))))
    trimmed = [_NO_BLANK_ENDS.search(text, *run.span()) for run in runs]
    return tuple(run.span() for run in trimmed if run)
