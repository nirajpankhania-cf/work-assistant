"""M9: a model names the secrets the patterns miss, and code decides what is cut (ARCHITECTURE.md §5.4).

The model gives quotes. Only what stands in the text is cut, and never a value that work depends on. The
gateway asks it for the Evidence agent and for what the employee says back, after the patterns.
"""

import json
import re
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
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
    r"|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?"
)
_WEEKDAY = r"(?:(?:mon|tues|wednes|thurs|fri|satur|sun)days?|mon|tues?|weds?|thu(?:rs?)?|fri|sat|sun)"
_CLOCK_OF_DATE = r"[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d{1,6})?)?(?:Z|[+-]\d{2}:?\d{2})?"
_FEW, _MANY = r"\d{1,3}(?:[.,]\d+)?", r"\d(?:[\d.,]{0,12}\d)?[km]?"
_PER = r"(?:/(?:hour|day|night|week|month))?"
# Parts in capitals only, one of them with a number: wren-wolf-42 and WREN-WOLF-MOSS are passwords.
_NUMBERED = r"[A-Z]{0,3}\d{1,8}"
_ID = rf"(?<![A-Z\d]-)(?=[A-Z]+\d*-)(?:[A-Z]+-)*{_NUMBERED}(?:-(?:[A-Z]+|{_NUMBERED}))*"
# 12-24-36 opens a padlock, so it is no date here.
_KINDS = (
    rf"{_YEAR}[-/.]{_MONTH}[-/.]{_DAY}(?:{_CLOCK_OF_DATE})?",
    rf"{_DAY}[/.]{_DAY}[/.](?:{_YEAR}|\d{{2}})",
    rf"{_DAY}/{_MONTH}",  # not 3/14: a card that ends in 04/29 looks the same
    rf"{_DAY}-(?:{_DAY}-{_YEAR}|{_MONTH}-\d{{2}})",  # with a short year, a real month
    rf"{_NTH}(?:{_TO}{_NTH})?(?:\s+(?:of\s+)?|-){_MONTH_NAME}(?:(?:,?\s+|-)(?:{_YEAR}|['\u2019]\d{{2}}))?",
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


def _whole(pattern: str) -> str:
    """It ends with a word, and not inside a longer row of digits: 12:34 is no time in 12:34:56:78."""
    return rf"(?<!\w)(?:{pattern})(?!\w|(?<=\d)[-\u2013\u2014:./]\d)"


_RANGE_TO = rf"(?:{_TO}|/(?=\d{{4}}-))"
_VALUES = (_whole(_ID), *(f"(?i:{_whole(f'(?:{kind})(?:{_RANGE_TO}(?:{kind}))?')})" for kind in _KINDS))
_ENDINGS = r"(?i:['\u2019]s|-led)(?!\w)"
_MARKER = re.escape(WITHHELD)
_OF_ONE_TEXT: frozenset[FailureKind] = frozenset({"content_filter", "bad_schema"})
_ADDRESS = re.compile(r"[\w.+'-]+@(?:[\w-]+\.)+[A-Za-z]{2,}")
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

    __slots__ = ("_models", "_readings")

    def __init__(self, models: ModelPort) -> None:
        self._models = models
        self._readings: dict[str, TextReading] = {}  # what is known of each text

    def read(self, texts: Sequence[str], names: Collection[str]) -> tuple[TextReading, ...]:
        """One reading for each text, in order. `names`: known names, which are kept in any capitals."""
        for text in dict.fromkeys(texts):
            before = self._reading(text)
            try:
                if not before.was_read:
                    self._readings[text] = self._ask(text, names, before.spans)
            except ContractError:
                continue  # no call can hold this text
            except ModelFailure as failed:
                if failed.kind not in _OF_ONE_TEXT:
                    break  # the readers are down, and each text would wait for them again
            except Exception:  # a fault in our code. Its text may hold what was read, so it is not kept.
                break
        return tuple(self._reading(text) for text in texts)

    def _reading(self, text: str) -> TextReading:
        has_nothing = not _has_a_word(text.replace(WITHHELD, ""))
        return self._readings.get(text, TextReading((), was_read=has_nothing))

    def cut(self, value: Any, register: Register, names: Collection[str], *, by_employee: bool) -> Any:
        """The value with a marker in place of each secret that M9 finds in its texts. `by_employee`: the
        employee wrote them. A secret of another person's text is not carried into the employee's."""
        texts = dict.fromkeys(texts_in(value))
        self._join_readings(texts, register)
        # An attendee's address names a person, so no model is given it. The employee's own can be a secret.
        skipped = {text for text in texts if not by_employee and _ADDRESS.fullmatch(text.strip())}
        self.read([text for text in texts if text not in skipped], names)
        found = [text[slice(*span)] for text in texts for span in self._reading(text).spans]
        for secret in found:
            # A lone letter or mark is in nearly every text that goes out, and would stop them all. A cut
            # with a marker in it was registered when it was made.
            if sum(map(str.isalnum, secret)) > 1 and WITHHELD not in secret:
                register.add_secret(secret) if by_employee else register.add(secret)
        if found and by_employee:
            register.mark_own_secret()

        def cleaned(text: str) -> str:
            reading = self._reading(text)
            after = marked(text, [*reading.spans, *register.secrets_in(text)])
            if text not in skipped:
                register.mark_reading(after, was_read=reading.was_read)
            return after

        return each_text(value, cleaned)

    def _join_readings(self, texts: Collection[str], register: Register) -> None:
        """Gives each text the cuts of every text read before that is now the same. A source read again comes
        with the secrets cut that the register has learned since, and two sources can come to read alike."""
        for before, reading in tuple(self._readings.items()):
            cut = register.secrets_in(before)
            now = marked(before, cut)
            if cut and now in texts:
                known = self._reading(now)
                spans = {*known.spans, *_moved(reading, before, cut)}
                self._readings[now] = TextReading(tuple(sorted(spans)), known.was_read or reading.was_read)

    def _ask(self, text: str, names: Collection[str], before: Collection[Span]) -> TextReading:
        # One text in each call: measured, an odd text in the same call moved what was cut in another.
        given = json.dumps([{"number": 1, "text": text}], ensure_ascii=False, indent=1)
        call = ModelCall(call_id="M9", role="reader.mid", prompt_version="v1", input=given)
        found = self._models.ask(call, Cuts).output.secrets
        quotes = {cut.quote.strip() for cut in found}
        placed = {quote for quote in quotes if _places(quote, text)}
        was_read = placed == quotes and all(cut.text == 1 for cut in found)
        return TextReading(_cuts(placed, text, names, before), was_read)

    def __repr__(self) -> str:
        return f"<SecretReader: {sum(each.was_read for each in self._readings.values())} read>"

    def __reduce__(self) -> NoReturn:
        raise TypeError("what the secret reader holds is never saved")


def _cuts(
    quotes: Collection[str], text: str, names: Collection[str], before: Collection[Span]
) -> tuple[Span, ...]:
    """What the quotes cover and no kept value does. Marks alone beside a kept value are no secret.

    What was cut `before` stays cut, whatever is quoted or known now."""
    held = _at(before)
    named = {span for quote in quotes for span in _places(quote, text)}
    parts = [quote for quote in quotes if _is_short_for(quote, names)]
    gone = _at(named) - _at(_kept(text, [*names, *parts])) | held
    runs = re.finditer("x+", _drawn(gone, text))
    trimmed = [run.span() for each in runs if (run := _NO_BLANK_ENDS.search(text, *each.span()))]
    sure = {run for run in trimmed if run in named or not held.isdisjoint(range(*run))}
    return tuple(run for run in trimmed if _has_a_word(text[slice(*run)]) or run in sure)


def _moved(reading: TextReading, text: str, cut: Collection[Span]) -> list[Span]:
    """Where the reading's cuts stand once `cut` is marked in its text. One beside a marker takes it in."""
    drawn = marked(_drawn(_at(reading.spans), text), cut)
    return [run.span() for run in re.finditer(rf"(?:{_MARKER})*x(?:x|{_MARKER})*", drawn)]


def _places(quote: str, text: str) -> list[Span]:
    """Where the quote stands in the text as whole words, letter for letter."""
    if not quote:
        return []
    return [found.span() for found in re.finditer(rf"(?<!\w){re.escape(quote)}(?!\w)", text)]


def _is_short_for(quote: str, names: Collection[str]) -> bool:
    """Whether it stands as whole words in one known name. Nobody shortens a name to a number."""
    short = _spelled(re.sub(rf"{_ENDINGS}$", "", quote))
    return any(map(str.isalpha, quote)) and any(re.search(short, name) for name in names)


def _spelled(name: str) -> str:
    """A pattern for the name in each way it is written. The text is not changed, so places in it hold."""
    words = r"\s+".join("".join(map(_letter, word)) for word in normalize("NFC", name).split())
    return f"(?i:{_whole(words)})"


def _letter(letter: str) -> str:
    if letter in "'\u2019":
        return r"['\u2019]"
    whole, apart = re.escape(letter), re.escape(normalize("NFD", letter))
    return whole if whole == apart else f"(?:{whole}|{apart})"


def _kept(text: str, names: Collection[str]) -> list[Span]:
    """Each run between two spaces that work values and known names cover to the last letter and digit.

    Where a value ends cannot be told from the mark behind it: with one letter over, the run is a password.
    A space inside a value parts nothing, so a value is kept as a whole or not at all."""
    patterns = (*_VALUES, _ENDINGS, _MARKER, *(_spelled(name) for name in names))
    covered = _at(found.span() for each in patterns for found in re.finditer(each, text))
    rest = "".join("." if at in covered else letter for at, letter in enumerate(text))
    runs = [run.span() for run in re.finditer(r"\S+", rest) if not _has_a_word(run[0])]
    markers = [marker.span() for marker in re.finditer(_MARKER, text)]
    return markers + [run for run in runs if _has_a_word(text[slice(*run)])]


def _at(spans: Iterable[Span]) -> set[int]:
    return {at for span in spans for at in range(*span)}


def _drawn(places: Collection[int], text: str) -> str:
    """An x at each of the places in the text, and a space at each other."""
    return "".join("x" if at in places else " " for at in range(len(text)))


def _has_a_word(text: str) -> bool:
    return any(map(str.isalnum, text))
