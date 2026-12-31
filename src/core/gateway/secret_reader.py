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
from unicodedata import normalize

from pydantic import Field

from core.contracts import ContractError, Count, Shape, Text
from core.gateway.airlock import WITHHELD, Register, each_text, marked, texts_in
from core.gateway.secret_scan import Span
from core.ports.model import FailureKind, ModelCall, ModelFailure, ModelPort
from core.ports.service import GetRoute

# ---------- what work depends on, so no model may have it cut ----------
_DASH = r"[-\u2013\u2014]"
_TO = rf"\s?{_DASH}\s?"
_DAY, _MONTH, _YEAR = r"(?:0?[1-9]|[12]\d|3[01])", r"(?:0?[1-9]|1[0-2])", r"(?:19|20)\d{2}"
_NTH = rf"{_DAY}(?:st|nd|rd|th)?"
# Whole names and their usual short forms, so that "sunflower" and "marble 42" are no date.
_MONTH_NAME = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?"
    r"|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)
_WEEKDAY = r"(?:(?:mon|tues|wednes|thurs|fri|satur|sun)days?|mon|tues?|weds?|thu(?:rs?)?|fri|sat|sun)"
_CLOCK_OF_DATE = r"[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d{1,6})?)?(?:Z|[+-]\d{2}:?\d{2})?"
_FEW, _MANY = r"\d{1,3}(?:[.,]\d+)?", r"\d(?:[\d.,]{0,12}\d)?[km]?"
_PER = r"(?:/(?:hour|day|night|week|month))?"
# Parts in capitals only, one of them with a number: wren-wolf-42 and WREN-WOLF-MOSS are passwords.
_PART = r"(?:[A-Z]+|[A-Z]{0,3}\d{1,8})"
_ID = rf"(?=[A-Z][A-Z-]*\d){_PART}(?:-{_PART})+"
# 12-24-36 opens a padlock, so it is no date here.
_WORK_VALUE = "|".join(
    (
        rf"{_YEAR}[-/]{_MONTH}[-/]{_DAY}(?:{_CLOCK_OF_DATE})?",
        rf"{_DAY}[/.]{_DAY}[/.](?:{_YEAR}|\d{{2}})",
        rf"{_DAY}/{_MONTH}",  # not 3/14: a card that ends in 04/29 looks the same
        rf"{_DAY}-{_DAY}-{_YEAR}",
        rf"{_NTH}(?:{_TO}{_NTH})?(?:\s+(?:of\s+)?|-){_MONTH_NAME}(?:(?:,?\s+|-){_YEAR})?",
        rf"{_MONTH_NAME}\s+{_NTH}(?:{_DASH}{_NTH})?(?:,?\s+{_YEAR})?",
        rf"{_MONTH_NAME}\s+{_YEAR}",
        _WEEKDAY,
        r"\d{1,2}[:.]\d{2}(?:\s?[ap]\.?m\.?)?",
        rf"\d{{1,2}}(?:{_TO}\d{{1,2}})?\s?[ap]\.?m\.?",
        r"\d{1,2}h\d{2}m?",
        rf"{_FEW}(?:{_TO}{_FEW})?[\s-]?(?:h|hrs?|hours?|m|mins?|minutes?|days?|weeks?|months?|%){_PER}",
        rf"(?:(?:US)?[$\u20ac\u00a3]|USD|EUR|GBP)\s?{_MANY}(?:{_DASH}{_MANY})?{_PER}",
        rf"{_MANY}(?:{_TO}{_MANY})?\s?(?:[$\u20ac\u00a3]|USD|EUR|GBP|dollars?|euros?|pounds?){_PER}",
    )
)
# It ends at a space or a bracket. It ends at a mark only if the word does: "2 days!left" is a password.
_GAP = r"\s()\[\]{}<>\u201c\u201d\u2018"
_MARKS = r"[.,;:!?\u2026\"'\u2019\u2013\u2014-]*+"
_END = rf"(?:['\u2019]s)?(?={_MARKS}(?:[{_GAP}]|$))"
_JOINER = rf"(?:{_TO}|[/,])"
# (?>...) takes each value once, so a long row of near misses is read once.
_VALUE = rf"(?>(?:{_ID}|(?i:{_WORK_VALUE}))(?={_END}|{_JOINER}\S))"
_KEPT = re.compile(rf"(?<![^{_GAP}]){_MARKS}(?P<kept>{_VALUE}(?:{_JOINER}{_VALUE})*{_END})")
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

    __slots__ = ("_models", "_quotes", "_were_read")

    def __init__(self, models: ModelPort) -> None:
        self._models = models
        self._quotes: dict[str, set[str]] = {}  # what was found in each text, by any answer
        self._were_read: set[str] = set()  # the texts with a valid answer

    def read(self, texts: Sequence[str], names: Collection[str]) -> tuple[TextReading, ...]:
        """One reading for each text, in order. `names`: known names, which are kept in any capitals."""
        for text in [text for text in dict.fromkeys(texts) if not self._is_known(text)]:
            try:
                self._ask(text)
            except ContractError:
                continue  # no call can hold this text
            except ModelFailure as failed:
                if failed.kind not in _OF_ONE_TEXT:
                    break  # the readers are down, and each text would wait for them again
            except Exception:  # a fault in our code. Its text may hold what was read, so it is not kept.
                break
        readings = {text: self._reading(text, names) for text in dict.fromkeys(texts)}
        return tuple(readings[text] for text in texts)

    def _reading(self, text: str, names: Collection[str]) -> TextReading:
        return TextReading(_cuts(self._quotes.get(text, set()), text, names), self._is_known(text))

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

    def _is_known(self, text: str) -> bool:
        return text in self._were_read or not any(map(str.isalnum, text.replace(WITHHELD, "")))

    def _ask(self, text: str) -> None:
        """What an answer finds joins what was found before, so no later answer takes a cut back."""
        # One text in each call: measured, an odd text in the same call moved what was cut in another.
        given = json.dumps([{"number": 1, "text": text}], ensure_ascii=False, indent=1)
        call = ModelCall(call_id="M9", role="reader.mid", prompt_version="v1", input=given)
        found = self._models.ask(call, Cuts).output.secrets
        quotes = {cut.quote.strip() for cut in found}
        placed = {quote for quote in quotes if _places(quote, text)}
        self._quotes.setdefault(text, set()).update(placed)
        if placed == quotes and all(cut.text == 1 for cut in found):
            self._were_read.add(text)

    def __repr__(self) -> str:
        return f"<SecretReader: {len(self._were_read)} read>"

    def __reduce__(self) -> NoReturn:
        raise TypeError("what the secret reader holds is never saved")


def _cuts(quotes: Collection[str], text: str, names: Collection[str]) -> tuple[Span, ...]:
    if not quotes:
        return ()
    named = [span for quote in quotes if not _is_short_for(quote, names) for span in _places(quote, text)]
    return _without(named, _kept(text, names), text)


def _places(quote: str, text: str) -> list[Span]:
    """Where the quote stands in the text as whole words, letter for letter."""
    if not quote:
        return []
    return [found.span() for found in re.finditer(rf"(?<!\w){re.escape(quote)}(?!\w)", text)]


def _is_short_for(quote: str, names: Collection[str]) -> bool:
    """Whether its words stand in a row inside one known name. Nobody shortens a name to a number."""
    plain = _plain(quote)
    said = {plain, plain.removesuffix("'s"), plain.removesuffix("-led")}
    return any(map(str.isalpha, quote)) and any(
        f" {each} " in f" {_plain(name)} " for name in names for each in said
    )


def _plain(words: str) -> str:
    return " ".join(normalize("NFC", words).replace("\u2019", "'").casefold().split())


def _spelled(name: str) -> str:
    """A pattern for the name in each way it is written. The text is not changed, so places in it hold."""
    words = r"\s+".join("".join(map(_letter, word)) for word in normalize("NFC", name).split())
    return rf"(?<![\w-]){words}(?:-led|['\u2019]s)?(?![\w-])"


def _letter(letter: str) -> str:
    if letter in "'\u2019":
        return r"['\u2019]"
    whole, apart = re.escape(letter), re.escape(normalize("NFD", letter))
    return whole if whole == apart else f"(?:{whole}|{apart})"


def _kept(text: str, names: Collection[str]) -> list[Span]:
    marks = re.finditer(re.escape(WITHHELD), text)
    found = [re.finditer(_spelled(name), text, re.I) for name in names if name.strip()]
    values = [value.span("kept") for value in _KEPT.finditer(text)]
    return values + [each.span() for each in (*marks, *chain.from_iterable(found))]


def _without(spans: list[Span], kept: list[Span], text: str) -> tuple[Span, ...]:
    """What the spans cover and `kept` does not, in order. Marks alone beside a kept value are no secret."""
    gone = {at for start, end in spans for at in range(start, end)}
    gone -= {at for start, end in kept for at in range(start, end)}
    runs = re.finditer("x+", "".join("x" if at in gone else " " for at in range(len(text))))
    trimmed = [run.span() for each in runs if (run := _NO_BLANK_ENDS.search(text, *each.span()))]
    return tuple(run for run in trimmed if any(map(str.isalnum, text[slice(*run)])) or run in spans)
