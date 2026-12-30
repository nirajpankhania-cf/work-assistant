"""The Evidence agent: text read into typed facts, each held to its quote (ARCHITECTURE.md §2.2, §5.3).

Authorship comes from the record, set by code. A reader says what a text states and nothing about who
wrote it, which record it is, or what to do.
"""

import hashlib
import json
import re
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import date, time
from functools import partial
from itertools import pairwise
from typing import Any, Literal

from pydantic import JsonValue

from core.contracts import About, AnswerFact, ContractError, EventFact, Id, Shape, Span, WorkClaim
from core.graph.build import GraphBuilder, ReadFailed
from core.llm.prompts.evidence import (
    M2_VERSION,
    M3_VERSION,
    M4_VERSION,
    M6_ASKED_VERSION,
    M6_PROJECT_VERSION,
    M6_RESOURCE_VERSION,
    M6_SESSION_VERSION,
    M6_SHORTENED_VERSION,
    M11_ANSWER_VERSION,
    M11_WORK_VERSION,
    answer_input,
    asked_input,
    cancel_input,
    project_input,
    resource_input,
    session_input,
    shortened_input,
    work_input,
)
from core.llm.readings import (
    AnswerReading,
    AnswerReadings,
    CancelReading,
    ChoiceReading,
    WorkReading,
    WorkReadings,
)
from core.ports.graph_store import Edge, Node, TaskGraph, UnknownNode
from core.ports.model import CallId, ModelCall, ModelFailure, ModelPort
from core.ports.service import GetRoute, ServiceRead, ServiceReader
from core.records import Answer, CalendarEvent, Message, Note, Record

_CALENDAR: GetRoute = "/v1/employees/{id}/calendar"
_NOTES: GetRoute = "/v1/employees/{id}/notes"
_MESSAGES: GetRoute = "/v1/employees/{id}/messages"


Reason = Literal[
    "quote_not_in_source",
    "minutes_disagree",
    "another_day",
    "model_failure",
    "not_in_the_list",
    "text_withheld",
    "contradicts_itself",
]


Disposition = Literal["work", "same_session", "no_work", "undecided", "generic"]


class Unread(Shape):
    """A reading that gave no fact. Never "nothing found": the caller ends the task as clarify (§8.1)."""

    call_id: CallId
    source_id: Id
    reason: Reason


class WeekEvidence(Shape):
    """What one run over a week left in the task's graph."""

    failed: ReadFailed | None = None  # the week could not be loaded, so no source was read
    claim_ids: tuple[Id, ...] = ()
    event_ids: tuple[Id, ...] = ()  # every calendar entry in the window, private ones too
    canceled_event_ids: tuple[Id, ...] = ()
    unread: tuple[Unread, ...] = ()


@dataclass
class _Found:
    claim_ids: list[str] = field(default_factory=list)
    canceled: list[str] = field(default_factory=list)
    unread: list[Unread] = field(default_factory=list)


class _Kept:
    """Passes each read on and keeps its body, so the week is read once for the graph and for the readers."""

    def __init__(self, reader: ServiceReader) -> None:
        self._reader = reader
        self.bodies: dict[GetRoute, Mapping[str, Any]] = {}

    def read(self, call: ServiceRead) -> dict[str, JsonValue]:
        body = self._reader.read(call)
        self.bodies[call.route] = body
        return body

    def rows[RecordT: Record](self, route: GetRoute, key: str, shape: type[RecordT]) -> list[RecordT]:
        """Typed again from what the builder has already checked and stored."""
        return [shape.model_validate_json(json.dumps(row)) for row in self.bodies[route][key]]


class _OneTask:
    """One task's graph as the builder's store. A window holds no company record."""

    def __init__(self, graph: TaskGraph) -> None:
        self._graph = graph

    def task(self, _task_id: str, _employee_id: str) -> TaskGraph:
        return self._graph

    def put_reference(self, _item: Node | Edge) -> None:
        raise ContractError("a company record in the window of one employee")

    def export(self, _task_id: str) -> str:
        raise NotImplementedError


def read_week(
    *,
    reader: ServiceReader,
    graph: TaskGraph,
    models: ModelPort,
    task_id: str,
    employee_id: str,
    first: date,
    last: date,
    organizer_text: Callable[[str], str | None],
) -> WeekEvidence:
    """Loads the days the caller picked into the task's graph and reads their text into facts."""
    kept = _Kept(reader)
    loaded = GraphBuilder(kept, _OneTask(graph), task_id, employee_id).load_window(first, last)
    if isinstance(loaded, ReadFailed):
        return WeekEvidence(failed=loaded)  # nothing was stored and nothing was read (§3.2)
    found = _Found()
    for note in kept.rows(_NOTES, "notes", Note):
        _read_work(graph, models, found, note.note_id, note.text, note.day)
    for message in kept.rows(_MESSAGES, "messages", Message):
        if message.author_role != "employee":
            continue  # only the employee's own words state work (§5.3). The author was set at the gateway.
        _read_work(graph, models, found, message.msg_id, _words(message), message.sent_at.date())
    events = sorted(
        kept.rows(_CALENDAR, "events", CalendarEvent), key=lambda each: (each.day, each.start, each.event_id)
    )
    for message in kept.rows(_MESSAGES, "messages", Message):
        # The organizer rule (§5.3): a sender may cancel an entry they organize, and no other.
        own = [each for each in events if each.organizer == message.sender]
        if message.author_role == "third_party" and own:
            _read_cancellation(graph, models, found, message, own, organizer_text)
    return WeekEvidence(
        claim_ids=tuple(found.claim_ids),
        event_ids=tuple(each.event_id for each in events),
        canceled_event_ids=tuple(found.canceled),
        unread=tuple(found.unread),
    )


class AnswerEvidence(Shape):
    """What one answer left in the task's graph."""

    disposition: Disposition | None = None  # what the SETTLES edge says. None: no edge was stored.
    facts: tuple[AnswerFact, ...] = ()  # each one that passed its checks
    claim_ids: tuple[Id, ...] = ()
    unread: tuple[Unread, ...] = ()


def read_answer(*, graph: TaskGraph, models: ModelPort, answer: Answer, about: About) -> AnswerEvidence:
    """M4. The answer is the employee's own, so it may settle the entry it is about and state work."""
    found = _Found()
    props: dict[str, JsonValue] = {**answer.model_dump(mode="json"), "author_role": "employee"}
    graph.put_node(Node(id=answer.answer_id, type="Answer", props=props, raw=answer.text))
    slot = _slot(graph, about)
    call = ModelCall(
        call_id="M4", role="reader.mid", prompt_version=M4_VERSION, input=answer_input(answer.text, slot)
    )
    read = _ask(graph, models, call, AnswerReadings, found, answer.answer_id)
    facts: list[AnswerFact] = []
    said: list[Disposition] = []
    again = partial(_answer_agrees, graph, models, call, read, answer.text) if read else None
    for position, reading in enumerate(read.facts if read else ()):
        fact = _checked(reading, answer, about, again)
        if not isinstance(fact, AnswerFact):
            found.unread.append(Unread(call_id="M4", source_id=answer.answer_id, reason=fact))
            continue
        if fact.minutes and fact.category and slot:
            claim = WorkClaim(
                day=slot[0],
                minutes=fact.minutes,
                category=fact.category,
                project_mention=fact.project_mention,
                span=fact.span,
            )
            claim_id = f"claim:{answer.answer_id}:{about.id}:{position}"
            keep_claim(graph, claim_id, claim)
            found.claim_ids.append(claim_id)
        facts.append(fact)
        said.append(reading.disposition)
    # One thing said settles it that way. Two different things settle nothing, and Q2a keeps the entry open.
    disposition: Disposition | None = said[0] if len(set(said)) == 1 else "undecided" if said else None
    if disposition is not None and about.type == "event":  # SETTLES points at a calendar entry (§3.1)
        settles: dict[str, JsonValue] = {"disposition": disposition}
        graph.put_edge(Edge(src=answer.answer_id, type="SETTLES", dst=about.id, props=settles))
    return AnswerEvidence(
        disposition=disposition,
        facts=tuple(facts),
        claim_ids=tuple(found.claim_ids),
        unread=tuple(found.unread),
    )


def pick_project(
    graph: TaskGraph, models: ModelPort, words: str, projects: Sequence[Sequence[str]]
) -> int | None:
    """M6. `projects` holds every name of each project. None: the words name none for certain."""
    return _pick(graph, models, M6_PROJECT_VERSION, project_input(words, projects), len(projects))


def pick_shortened(
    graph: TaskGraph,
    models: ModelPort,
    work: str,
    *,
    week: Sequence[tuple[str, int]],
    projects: Sequence[Sequence[str]],
) -> int | None:
    """M6. The project a sentence names in short, read beside the work that code matched."""
    return _pick(graph, models, M6_SHORTENED_VERSION, shortened_input(work, week, projects), len(projects))


def pick_asked(
    graph: TaskGraph, models: ModelPort, answer: str, projects: Sequence[Sequence[str]]
) -> int | None:
    """M6. The project an answer chooses, of those the question named."""
    return _pick(graph, models, M6_ASKED_VERSION, asked_input(answer, projects), len(projects))


def pick_resource(
    graph: TaskGraph, models: ModelPort, request: str, *, words: str, resources: Sequence[Sequence[str]]
) -> int | None:
    """M6. The resource a request asks for. `words` is what the request calls it."""
    return _pick(
        graph, models, M6_RESOURCE_VERSION, resource_input(request, words, resources), len(resources)
    )


def pick_session(
    graph: TaskGraph, models: ModelPort, entry: tuple[date, time, time, str], stated: Sequence[str]
) -> int | None:
    """M6. Which piece of stated work was the time in this calendar entry. None: none for certain."""
    if not stated:
        return None
    return _pick(graph, models, M6_SESSION_VERSION, session_input(entry, stated), len(stated))


def _pick(graph: TaskGraph, models: ModelPort, version: str, listed: str, length: int) -> int | None:
    """The closed-set rule (§2.2). A failed reading and a wrong index are both none: nobody guesses."""
    call = ModelCall(call_id="M6", role="reader.small", prompt_version=version, input=listed)
    read = _ask(graph, models, call, ChoiceReading, _Found(), "list")
    if read is None or read.index is None or read.index >= length:
        return None
    return read.index


def _checked(
    reading: AnswerReading, answer: Answer, about: About, again: Callable[[], bool] | None
) -> AnswerFact | Reason:
    """The frozen fact, or why there is none. Only stated work carries minutes to read again."""
    if not is_quoted_from(reading.quote, answer.text):
        return "quote_not_in_source"
    try:
        fact = AnswerFact(
            about=about,
            disposition=reading.disposition,
            minutes=reading.minutes,
            category=reading.category,
            project_mention=reading.project_mention,
            span=Span(source_id=answer.answer_id, quote=reading.quote),
        )
    except ContractError:
        return "contradicts_itself"
    if fact.minutes is not None and minutes_stated(reading.quote) != fact.minutes and not (again and again()):
        return "minutes_disagree"
    return fact


def _slot(graph: TaskGraph, about: About) -> tuple[date, time, time] | None:
    """The day and times of the entry a question was about, from the graph. None for the request itself."""
    if about.type != "event":
        return None
    entry = CalendarEvent.model_validate_json(json.dumps(graph.node(about.id).props))
    return entry.day, entry.start, entry.end


def _words(message: Message) -> str:
    if message.text is None:
        raise ContractError("a message without its text was put to a reader")
    return message.text


def _read_work(
    graph: TaskGraph, models: ModelPort, found: _Found, source_id: str, text: str, day: date
) -> None:
    """M2 on one source the employee wrote. A claim's ID comes from its source and its position."""
    call = ModelCall(call_id="M2", role="reader.mid", prompt_version=M2_VERSION, input=work_input(text, day))
    read = _ask(graph, models, call, WorkReadings, found, source_id)
    for position, reading in enumerate(read.claims if read else ()):
        # The day is the source's own, set by code. Work the text puts elsewhere is not guessed a day.
        refused = (
            "another_day" if reading.another_day else _work_refused(reading.quote, reading.minutes, text)
        )
        if refused == "minutes_disagree" and read and _work_agrees(graph, models, call, read, text):
            refused = None
        if refused:
            found.unread.append(Unread(call_id="M2", source_id=source_id, reason=refused))
            continue
        claim = WorkClaim(
            day=day,
            minutes=reading.minutes,
            category=reading.category,
            project_mention=reading.project_mention,
            destination_mention=reading.destination_mention,
            span=Span(source_id=source_id, quote=reading.quote),
        )
        claim_id = f"claim:{source_id}:{position}"
        keep_claim(graph, claim_id, claim)
        found.claim_ids.append(claim_id)


def _work_agrees(graph: TaskGraph, models: ModelPort, call: ModelCall, read: WorkReadings, text: str) -> bool:
    """M11 on a note or an own message: the same pieces of work, each with the same amount and kind."""
    second = _read_again(graph, models, call, M11_WORK_VERSION, WorkReadings)
    return second is not None and _same(
        [_work_piece(text, each) for each in read.claims],
        [_work_piece(text, each) for each in second.claims],
    )


def _answer_agrees(
    graph: TaskGraph, models: ModelPort, call: ModelCall, read: AnswerReadings, text: str
) -> bool:
    """M11 on an answer: it settles the same things, with the same amounts."""
    second = _read_again(graph, models, call, M11_ANSWER_VERSION, AnswerReadings)
    return second is not None and _same(
        [_answer_piece(text, each) for each in read.facts],
        [_answer_piece(text, each) for each in second.facts],
    )


def _read_again[OutputT: Shape](
    graph: TaskGraph, models: ModelPort, call: ModelCall, version: str, output: type[OutputT]
) -> OutputT | None:
    """The same text, put to the larger reader. It is not told what the first one said. It is asked once for
    each source, because the reading is kept. A failure is no agreement, and the first check stands."""
    again = ModelCall(call_id="M11", role="reader.large", prompt_version=version, input=call.input)
    return _ask(graph, models, again, output, _Found(), "again")


@dataclass(frozen=True)
class _Piece:
    """One thing a reading states, and where its quote stands in the text. `first` is -1 when it does not."""

    first: int
    last: int
    minutes: int | None
    kind: tuple[str | bool | None, ...]
    project: str | None


def _work_piece(text: str, read: WorkReading) -> _Piece:
    return _piece(text, read.quote, read.minutes, (read.category, read.another_day), read.project_mention)


def _answer_piece(text: str, read: AnswerReading) -> _Piece:
    return _piece(text, read.quote, read.minutes, (read.disposition, read.category), read.project_mention)


def _piece(
    text: str, quote: str, minutes: int | None, kind: tuple[str | bool | None, ...], project: str | None
) -> _Piece:
    first = text.index(quote) if is_quoted_from(quote, text) else -1
    return _Piece(first, first + len(quote), minutes, kind, project)


def _same(first: Sequence[_Piece], second: Sequence[_Piece]) -> bool:
    """Both readings state the same things in the order of the text. Every quote must stand in the text.

    Where they do not, one may give as several entries what the other gives as one (D-75). Then each line must
    also name the same project, so that nothing but the grouping differs from a reading that would agree.
    """
    if any(each.first < 0 for each in (*first, *second)):
        return False
    as_read = [[(each.minutes, each.kind) for each in _in_order(read)] for read in (first, second)]
    if as_read[0] == as_read[1]:
        return True
    one, other = _grouped_as(second, first), _grouped_as(first, second)
    joined = [[(each.minutes, each.kind, each.project) for each in read] for read in (one, other)]
    return joined[0] == joined[1]


def _grouped_as(wholes: Sequence[_Piece], read: Sequence[_Piece]) -> list[_Piece]:
    """`read` in the order of the text, with its pieces joined where the other reading quotes them as one.

    "9 to 12 and 1 to 4 on the audit" is one piece of work or two, and both are right (D-75). Pieces are
    joined only when no two of their quotes overlap, each has an amount, they add up, and each is of the
    kind and the project of the whole. Then no line of the timesheet can differ.
    """
    joined = list(read)
    for whole in wholes:
        parts = [each for each in joined if whole.first <= each.first and each.last <= whole.last]
        alike = all(each.kind == whole.kind and each.project == whole.project for each in parts)
        apart = all(one.last <= after.first for one, after in pairwise(_in_order(parts)))
        amounts = [each.minutes for each in parts if each.minutes]
        if parts and apart and alike and len(amounts) == len(parts) and sum(amounts) == whole.minutes:
            joined = [each for each in joined if each not in parts] + [whole]
    return _in_order(joined)


def _in_order(read: Sequence[_Piece]) -> list[_Piece]:
    """In the order of the text. Pieces that start at one place stay in the order they were given."""
    return sorted(read, key=lambda each: each.first)


def _read_cancellation(
    graph: TaskGraph,
    models: ModelPort,
    found: _Found,
    message: Message,
    candidates: list[CalendarEvent],
    organizer_text: Callable[[str], str | None],
) -> None:
    """M3, the one reader a third party's text may reach (§5.3). All it can say is which entry is canceled."""
    text = organizer_text(message.msg_id)
    if text is None:
        found.unread.append(Unread(call_id="M3", source_id=message.msg_id, reason="text_withheld"))
        return
    listed = [(each.day, each.start, each.end, each.title or "") for each in candidates]
    call = ModelCall(
        call_id="M3",
        role="reader.mid",
        prompt_version=M3_VERSION,
        input=cancel_input(text, message.sent_at, listed),
    )
    # Kept by its IDs. A digest of the text would let anyone who can guess the text check the guess.
    kept_as = "|".join((message.msg_id, *(each.event_id for each in candidates)))
    read = _ask(graph, models, call, CancelReading, found, message.msg_id, kept_as)
    if read is None:
        return
    index = _canceled_index(message.msg_id, read)
    if index is None:
        return
    if not 0 <= index < len(candidates):
        found.unread.append(Unread(call_id="M3", source_id=message.msg_id, reason="not_in_the_list"))
        return
    graph.put_edge(Edge(src=message.msg_id, type="CANCELS", dst=candidates[index].event_id))
    found.canceled.append(candidates[index].event_id)


def _canceled_index(msg_id: str, read: CancelReading) -> int | None:
    """The index of a cancellation, None for no cancellation, and -1 for a reading that contradicts itself."""
    try:
        return EventFact(msg_id=msg_id, kind=read.kind, event_index=read.event_index).event_index
    except ContractError:
        return -1


def _ask[OutputT: Shape](
    graph: TaskGraph,
    models: ModelPort,
    call: ModelCall,
    output: type[OutputT],
    found: _Found,
    source_id: str,
    kept_as: str | None = None,
) -> OutputT | None:
    """One reading, or None with the failure named. A failure is not an empty reading (§8.1 rule 2).

    A reading is kept in the graph and used again when the same is asked. The store has no delete, so after a
    restart a second reading that differed would leave the first one's facts beside its own.
    """
    kept_id = f"reading:{call.call_id}:{kept_as or _digest(call)}"
    with suppress(UnknownNode, ContractError):  # none is kept, or one of an older shape
        return output.model_validate_json(json.dumps(graph.node(kept_id).props))
    try:
        read = models.ask(call, output).output
    except ModelFailure:
        found.unread.append(Unread(call_id=call.call_id, source_id=source_id, reason="model_failure"))
        return None
    graph.put_node(Node(id=kept_id, type="Finding", props=read.model_dump(mode="json")))
    return read


def _digest(call: ModelCall) -> str:
    return hashlib.sha256(call.model_dump_json().encode()).hexdigest()


def _work_refused(quote: str, minutes: int, text: str) -> Reason | None:
    """The span rule (§2.2): the quote is in the source, and read again it states the same minutes."""
    if not is_quoted_from(quote, text):
        return "quote_not_in_source"
    if minutes_stated(quote) != minutes:
        return "minutes_disagree"
    return None


def keep_claim(graph: TaskGraph, claim_id: str, claim: WorkClaim) -> None:
    """The store refuses the link unless the source is the employee's own (D-27)."""
    graph.put_node(Node(id=claim_id, type="WorkClaim", props=claim.model_dump(mode="json")))
    graph.put_edge(
        Edge(src=claim.span.source_id, type="STATES", dst=claim_id, props={"quote": claim.span.quote})
    )


_NAMED = ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve")
_WORDS = {"a": 1, "an": 1, "another": 1} | {name: count for count, name in enumerate(_NAMED, start=1)}
_SIGNS = {"¼": 0.25, "½": 0.5, "¾": 0.75}
_FRACTION = r"(?:[¼½¾]|1/2|[13]/4)"
_DIGITS = rf"(?:\d+(?:\.\d+|\s*[¼½¾]|\s+(?:and\s+)?(?:1/2|[13]/4))?|{_FRACTION})"
_WORD = "|".join(_WORDS)
_HOUR_UNIT, _MINUTE_UNIT = r"(?:hours?|hrs?)", r"(?:minutes?|mins?)"
_AND_A_HALF = r"\s+and\s+a\s+half"
_HALF_HOUR = rf"(?P<half_hour>half(?:\s+an?\s+|\s+|-){_HOUR_UNIT})"
# A number word needs a space and a whole unit word after it: "9 am" is not a minute.
_HOURS = (
    rf"(?:(?P<hours>{_DIGITS})(?:(?P<half_d>{_AND_A_HALF})\s+|\s*)(?:{_HOUR_UNIT}|h)"
    rf"|(?P<hours_word>{_WORD})(?P<half_w>{_AND_A_HALF})?\s+{_HOUR_UNIT})"
)
_MINUTES = rf"(?:(?P<minutes>{_DIGITS})\s*(?:{_MINUTE_UNIT}|m)|(?P<minutes_word>{_WORD})\s+{_MINUTE_UNIT})"
# "1h30", "1h 30m" and "an hour and a half" are one length of time, so what follows the hours rides on them.
# A spaced number with no unit, as in "1 hr 30", may also start a date or a count: "2h 15 Jul".
# It is read as minutes only when nothing after it says otherwise.
_AFTER_HOURS = (
    rf"(?:(?P<bare>\d{{1,2}})|\s*(?:and\s+)?(?P<more>\d{{1,2}})\s*(?:{_MINUTE_UNIT}|m)"
    rf"|\s+(?P<spaced>[0-5][05])(?=\s*(?:$|[,;)]|\.(?!\d))|\s+(?:on|for|-|[a-z]+ing)\s)"
    rf"|(?P<half>{_AND_A_HALF}))?"
)
_DURATION = re.compile(
    rf"(?<![\w.:-])(?<!\d/)(?:{_HALF_HOUR}|{_HOURS}{_AFTER_HOURS}|{_MINUTES})(?!\w)", re.IGNORECASE
)
_FIRST_OF_TWO = rf"(?:{_DIGITS}|{_WORD})(?:{_AND_A_HALF})?"
# "2 to 3 hours". A date or a time before a dash is not a first amount: "9:00 - 2 hours".
_UP_TO = re.compile(
    rf"(?<![\w:/.-]){_FIRST_OF_TWO}"
    rf"(?:\s+(?:(?:up\s+)?to|till|until|or)\s+|\s*[\N{{EN DASH}}\N{{EM DASH}}-]\s*)$",
    re.IGNORECASE,
)
_BETWEEN = re.compile(rf"\bbetween\s+{_FIRST_OF_TWO}\s+and\s+$", re.IGNORECASE)
_HALVES = ("half", "half_hour", "half_d", "half_w")


def minutes_stated(quote: str) -> int | None:
    """The one length of time the quote states, in whole minutes. None when it states none, or several."""
    found = list(_DURATION.finditer(quote))
    if len(found) != 1:
        return None
    part = found[0]
    before = quote[: part.start()]
    if _UP_TO.search(before) or _BETWEEN.search(before):
        return None  # "2 to 3 hours" and "between 2 and 3 hours" are not one length of time
    hours = _count(part["hours"], part["hours_word"]) + (0.5 if any(part[name] for name in _HALVES) else 0)
    minutes = _count(part["minutes"], part["minutes_word"]) + int(
        part["bare"] or part["more"] or part["spaced"] or 0
    )
    total = round(hours * 60 + minutes, 6)
    return int(total) if total.is_integer() and total > 0 else None  # never rounded into a fact


def _count(digits: str | None, word: str | None) -> float:
    if word:
        return _WORDS[word.lower()]
    return sum(_amount(part) for part in re.findall(rf"{_FRACTION}|\d+(?:\.\d+)?", digits or ""))


def _amount(part: str) -> float:
    """One number: 3, 1.5, ½ or 3/4."""
    if part in _SIGNS:
        return _SIGNS[part]
    top, _, bottom = part.partition("/")
    return float(top) / float(bottom or 1)


def is_quoted_from(quote: str, source: str) -> bool:
    """The span rule: the quote stands in the source exactly, letter for letter."""
    return bool(quote.strip()) and quote in source  # an empty quote is in every source
