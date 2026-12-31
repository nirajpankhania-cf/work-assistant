"""The airlock: what of a body may leave the gateway (ARCHITECTURE.md §5.3, §5.4).

Pure functions over one response body. No HTTP, clock, model or file. The only thing they change is the
register they are given. A row of an unexpected shape is withheld, never passed through. `OrganizerTexts` is
the one narrow way through for a third party's text (§5.3).

What a model finds beyond the patterns is cut after `admit`, by the gateway (`secret_reader.py`, M9).
"""

import re
from collections.abc import Callable, Iterable, Iterator, Mapping
from functools import partial
from typing import Any, NoReturn

from core.gateway.secret_scan import Span, folded, secret_spans
from core.ports.service import GetRoute

Row = dict[str, Any]
WITHHELD = "[withheld]"  # visible, so that a quote across a cut cannot pass for the source's own text
_DEEPEST = 12  # no record is nested half as deep
_RUN = 6  # this many words in a row from a longer text are a quote of it
_LONG_ENOUGH = 6  # a shorter secret is also a year, a time or a word
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_TIME = re.compile(r"[0-9]{2}:[0-9]{2}(:[0-9]{2})?")
_MOMENT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:.]{5,15}(Z|[+-][0-9]{2}:[0-9]{2})?")
_ADDRESS = re.compile(r"[^\s@\"<>(),;:]{1,64}@[^\s@\"<>(),;:]{1,255}")
_WORD = re.compile(r"[^\W_]+")
_ESCAPE = re.compile(r"""\\(?:u([0-9a-fA-F]{4})|["\\/bfnrt])""")
_FLAG = re.compile(r"[a-z][a-z_]{0,19}")


class Register:
    """The strings the airlock cut from one task's sources, in memory only (§5.4).

    It shows a count, never a value, and it cannot be copied or saved.
    """

    __slots__ = ("_cut", "_is_lost", "_own_secret_was_cut", "_secrets", "_unread")

    def __init__(self) -> None:
        self._cut: set[str] = set()
        self._is_lost = False
        self._own_secret_was_cut = False
        self._secrets: set[str] = set()
        self._unread: set[str] = set()

    def add(self, text: str) -> None:
        if text.strip() and not _is_moment(text):  # a blank or a day is in every output
            self._cut.add(text)

    def lose(self) -> None:
        """What was cut cannot be read again, so from now on any text could be private."""
        self._is_lost = True

    def add_secret(self, text: str) -> None:
        self.add(text)
        if len(text) >= _LONG_ENOUGH:
            self._secrets.add(text)

    def mark_own_secret(self) -> None:
        self._own_secret_was_cut = True

    @property
    def own_secret_was_cut(self) -> bool:
        """Whether something that looks like a secret was cut from the employee's own words. A yes or a no, so
        that the message can tell them to change it. A lost register does not know, and says no."""
        return self._own_secret_was_cut

    def mark_reading(self, text: str, *, was_read: bool) -> None:
        """Whether M9 read this text, given as it leaves the airlock. A later reading takes the place of an
        earlier one."""
        if was_read:
            self._unread.discard(text)
        else:
            self._unread.add(text)

    def is_unread(self, text: str) -> bool:
        """Whether M9 was to read this text and could not. It may hold a secret still, so it is not quoted."""
        return text in self._unread

    def secrets_in(self, text: str) -> list[Span]:
        """Where a secret already cut from one source stands in another."""
        return [
            found.span()
            for secret in self._secrets
            for found in re.finditer(rf"(?<!\w){re.escape(secret)}(?!\w)", text)
        ]

    def found_in(self, outbound: str) -> bool:
        """Whether a string that was cut stands in the text, as whole words in any capitals or spacing."""
        # A single word must keep its capitals: a title such as "Review" is also a common word.
        plain = folded(_unescaped(outbound))
        return self._is_lost or any(
            _stands_in(folded(text), plain, text in self._secrets) for text in self._cut
        )

    def __repr__(self) -> str:
        return f"<Register: {len(self._cut)} withheld>"

    def __reduce__(self) -> NoReturn:
        raise TypeError("the restricted register is never saved")


class OrganizerTexts:
    """The one way past the airlock for a third party's text (§5.3), in memory only. M3 may read a message to
    this employee whose sender organizes an open entry in the window last read. The register holds it too."""

    __slots__ = ("_employee_id", "_organizers", "_texts")

    def __init__(self, employee_id: str) -> None:
        self._employee_id = employee_id
        self._organizers: set[str] = set()
        self._texts: dict[str, tuple[str, str]] = {}  # each message's sender and text

    def keep(self, route: GetRoute, body: Row, admitted: Row) -> None:
        """`body` is the reply as received. `admitted` says which entries are open and who wrote what."""
        if route == "/v1/employees/{id}/calendar":
            # A private entry has no organizer past the airlock.
            who = [row.get("organizer") for row in self._own(admitted, "events")]
            self._organizers = {each for each in who if isinstance(each, str) and each}
        elif route == "/v1/employees/{id}/messages":
            rows = admitted.get("messages") or []
            others = [row["msg_id"] for row in rows if row["author_role"] == "third_party"]
            self._texts = {
                row["msg_id"]: (row["from"], row["text"])
                for row in self._own(body, "messages")
                if row.get("msg_id") in others and isinstance(row.get("text"), str)
            }

    def _own(self, body: Row, key: str) -> list[Row]:
        rows = body.get(key)
        if not isinstance(rows, list):
            return []
        return [row for row in rows if isinstance(row, dict) and row.get("employee_id") == self._employee_id]

    def text(self, msg_id: str) -> str | None:
        sender, text = self._texts.get(msg_id, (None, None))
        return text if sender in self._organizers else None

    def __reduce__(self) -> NoReturn:
        raise TypeError("a third party's text is never saved")


def _stands_in(private: str, outbound: str, is_secret: bool) -> bool:
    """Both texts folded."""
    words = _WORD.findall(private)
    if not words:
        return private in outbound
    if len(words) == 1 and not is_secret:
        # A number inside a date, a time or an ID is not the private one.
        whole = rf"(?<![\w:/-]){words[0]}(?![\w:/-])"
        return words[0] in _WORD.findall(outbound) and (
            not words[0].isdigit() or re.search(whole, outbound) is not None
        )
    said = _joined(_WORD.findall(outbound)).casefold()
    starts = range(max(len(words) - _RUN, 0) + 1)
    return any(_joined(words[at : at + _RUN]).casefold() in said for at in starts)


def _unescaped(text: str) -> str:
    """The text with each JSON escape read, so that `\\nLattice` is not the word `nLattice`."""
    return _ESCAPE.sub(lambda found: chr(int(found[1], 16)) if found[1] else " ", text)


def _is_moment(text: str) -> bool:
    return any(_fits(shape, text) for shape in (_DAY, _TIME, _MOMENT))


def _joined(words: list[str]) -> str:
    return f" {' '.join(words)} "  # the spaces at the ends keep a match on whole words


def admit(route: GetRoute, body: Row, register: Register, own_address: str | None) -> Row:
    """The body an agent may see. What is cut from it goes to the register."""
    if route in UNSCANNED:
        return body
    admitted = _admit_rows(*_ROWS[route], body, register, own_address) if route in _ROWS else body
    cut = partial(cut_text, register=register, by_employee=route in OWN_WORDS)
    cleaned: Row = each_text(admitted, cut, partial(_register_all, register))
    return cleaned


def cut_text(text: str, register: Register, *, by_employee: bool = False) -> str:
    """The text with a marker in place of each secret. `by_employee`: the employee wrote it."""
    secrets, told_before = secret_spans(text), register.secrets_in(text)
    if by_employee and (secrets or told_before):
        register.mark_own_secret()
    for start, end in secrets:  # each one, for it may stand without the wider one around it in another source
        register.add_secret(text[start:end])
    return marked(text, [*secrets, *told_before])


def marked(text: str, spans: Iterable[Span]) -> str:
    """The text with one marker in place of each span, and of spans that overlap."""
    cleaned, last = "", 0
    for start, end in sorted(spans):
        if end > last:
            cleaned += text[last : max(start, last)] + (WITHHELD if start >= last else "")
            last = end
    return cleaned + text[last:]


def each_text(
    value: Any,
    change: Callable[[str], str],
    too_deep: Callable[[object], None] = lambda _: None,
    depth: int = 0,
) -> Any:
    """The value with `change` made to every text in it. IDs, dates and states are left alone, if they look
    like one. What is nested deeper than any record is left out and given to `too_deep`."""
    if depth > _DEEPEST:
        too_deep(value)
        return None
    if isinstance(value, str):
        return change(value)
    if isinstance(value, list):
        return [each_text(item, change, too_deep, depth + 1) for item in value]
    if isinstance(value, dict):
        return {
            name: item if is_id(name, item) else each_text(item, change, too_deep, depth + 1)
            for name, item in value.items()
        }
    return value


def texts_in(value: object) -> list[str]:
    """Every text that `each_text` would change, in order."""
    found: list[str] = []

    def note(text: str) -> str:
        found.append(text)
        return text

    each_text(value, note)
    return found


def _register_all(register: Register, value: object) -> None:
    for text in _strings(value):
        register.add(text)


def is_id(name: str, value: object) -> bool:
    """An ID, a date or a state by its field's name, if it looks like one. The secret patterns skip it."""
    return name in _NOT_TEXT and isinstance(value, str) and not re.search(r"\s", value)


def _admit_rows(
    key: str,
    keep: Callable[[Row, str | None], Row | None],
    body: Row,
    register: Register,
    own_address: str | None,
) -> Row:
    """The body with each row reduced to what `keep` lets through, and nothing else but its window."""
    admitted: Row = {name: body[name] for name in _WINDOW if _fits(_ID, body.get(name))}
    rows = body.get(key)
    if isinstance(rows, list):
        kept = [(row, keep(row, own_address) if isinstance(row, dict) else None) for row in rows]
        admitted[key] = [after for _, after in kept if after is not None]
        for before, after in kept:
            _register_cut(before, after, register, own_address)
    elif key in body:
        admitted[key] = []
        _register_cut(rows, None, register, own_address)
    return admitted


def _register_cut(before: object, after: object, register: Register, own_address: str | None) -> None:
    kept = {*_strings(after), own_address}
    for text in _strings(before):
        if text not in kept:
            register.add(text)


def _strings(value: object) -> Iterator[str]:
    """Every string that could be private. A loop, not a recursion: the service decides how deep a body is."""
    pending = [value]
    while pending:
        value = pending.pop()
        if isinstance(value, str):
            yield value
        elif isinstance(value, dict):
            pending.extend(v for k, v in value.items() if not (k in _NOT_PRIVATE and _fits(_ID, v)))
        elif isinstance(value, list):
            pending.extend(value)


def _event(row: Row, own_address: str | None) -> Row | None:
    """The row, or what a private event keeps. None withholds it."""
    if row.get("private") is False:
        return row
    kept = _only(row, _PRIVATE_EVENT)
    if kept is None:
        return None
    return {**kept, "private": True, "title": None, "location": None, "organizer": None, "attendees": []}


def _message(row: Row, own_address: str | None) -> Row | None:
    """The row as `records.Message` reads it. The author is decided here and nowhere else."""
    if _is_own(row.get("from"), own_address) and isinstance(row.get("text"), str):
        return {**row, "sender": row["from"], "author_role": "employee"}
    kept = _only(row, _THIRD_PARTY_MESSAGE)
    if kept is None:
        return None
    return {**kept, "sender": row["from"], "author_role": "third_party", "text": None}


def _is_own(sender: object, own_address: str | None) -> bool:
    """ASCII only: lower() turns the Kelvin sign into a k, so a look-alike address could pass as equal."""
    if not own_address or not isinstance(sender, str):
        return False
    return sender.isascii() and own_address.isascii() and sender.lower() == own_address.lower()


def _only(row: Row, shapes: Mapping[str, re.Pattern[str]]) -> Row | None:
    """The named fields. None if one holds anything but its own shape, because that could be private text."""
    if not all(_fits(shape, row.get(name)) for name, shape in shapes.items()):
        return None
    return {name: row[name] for name in shapes}


def _fits(shape: re.Pattern[str], value: object) -> bool:
    return isinstance(value, str) and shape.fullmatch(value) is not None


_NOT_PRIVATE = {"employee_id", "channel"}  # in many outputs, so a registered one would block them
_WINDOW = ("employee_id", "from", "to")
_PRIVATE_EVENT = {
    "event_id": _ID,
    "day": _DAY,
    "start": _TIME,
    "end": _TIME,
    "response": _FLAG,
    "status": _FLAG,
}
_THIRD_PARTY_MESSAGE = {"msg_id": _ID, "sent_at": _MOMENT, "from": _ADDRESS}
_ROWS: Mapping[GetRoute, tuple[str, Callable[[Row, str | None], Row | None]]] = {
    "/v1/employees/{id}/calendar": ("events", _event),
    "/v1/employees/{id}/messages": ("messages", _message),
}
# What is left of these past `_ROWS` is the employee's own words. An open event or a saved record can hold
# another person's.
OWN_WORDS: frozenset[GetRoute] = frozenset(
    {
        "/v1/tasks/{task_id}",
        "/v1/employees/{id}/notes",
        "/v1/employees/{id}/messages",
        "/v1/employees/{id}/preferences",
    }
)
# Company and fare data: nobody's private words. A route that is not here is scanned.
UNSCANNED: frozenset[GetRoute] = frozenset(
    {
        "/health",
        "/v1/employees",
        "/v1/employees/{id}",
        "/v1/employees/{id}/assignments",
        "/v1/employees/{id}/access",
        "/v1/groups/{id}",
        "/v1/clients",
        "/v1/clients/{id}",
        "/v1/projects",
        "/v1/projects/{id}",
        "/v1/codes",
        "/v1/codes/{code}",
        "/v1/cities",
        "/v1/cities/{id}",
        "/v1/resources",
        "/v1/resources/{id}",
        "/v1/travel/quotes",
        "/v1/travel/options/{option_id}",
        "/v1/travel/requests/{id}/requote",
        "/v1/policies",
        "/v1/policies/{id}",
    }
)
# Fields that hold an ID, a date or a state. One that holds a space is text after all, and is scanned.
_NOT_TEXT = frozenset(
    {
        *("task_id", "employee_id", "source_id", "note_id", "msg_id", "event_id", "request_id", "option_id"),
        *("ticket_id", "resource_id", "timesheet_id", "code", "charge_code", "ticket_type", "access_level"),
        *(
            "day",
            "start",
            "end",
            "from",
            "to",
            "sent_at",
            "received_at",
            "opened_at",
            "submitted_at",
            "amended_at",
        ),
        *(
            "at",
            "week_start",
            "depart_date",
            "return_date",
            "organizer",
            "sender",
            "author_role",
            "channel",
            "response",
            "status",
            "state",
        ),
    }
)
