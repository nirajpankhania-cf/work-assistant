"""What a person watches of one request: a list of recorded moments, each with its sentence and its time.

Every sentence rests on something the run recorded: a span of the trace, a row of the journal or a record in
the graph. What was not recorded is not told. The sentences say what was done. They never say what a model
thought, and never that a check passed when no span says so.
"""

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Literal

from core.contracts import (
    Confirmation,
    Declined,
    RouteReason,
)
from core.report.checks import said_by
from core.report.draft_table import Draft, table
from core.report.kept import Kept, Reply, count, day, long, place, words
from core.report.ops import Line

SERVER_ERROR, DECLINED = 500, 409
NEVER_LEFT = {"unsendable", "timeout", "unavailable"}  # of a POST (core/gateway/client.py). "lost" did leave.
By = Literal["", "model", "system", "check"]


@dataclass(frozen=True, slots=True)
class Said:
    """One turn of the conversation. A `note` is about the conversation and is nobody's words."""

    who: Literal["employee", "assistant", "note"]
    text: str
    draft: Draft | None = None


@dataclass(frozen=True, slots=True)
class Moment:
    says: str
    ms: int | None = None  # None: no span says how long it took
    by: By = ""  # who did it, where a span says so
    more: tuple[str, ...] = ()
    said: tuple[Said, ...] = ()


# ---------- the words ----------
STOPPED: Mapping[RouteReason, str] = {
    "already_held": "Decided to raise no ticket.",
    "already_recorded": "Decided to send nothing: it is recorded already.",
    "withheld": "Stopped: the employee does not want it sent.",
    "unsupported": "Decided to send nothing: this is outside what the assistant does.",
    "blocked": "Stopped: something is still open.",
    "history_unsettled": "Stopped: it is not clear if the access ever worked.",
    "record_unresolved": "Stopped: it is not clear which record is meant.",
    "not_ready": "Stopped: the employee is not ready.",
    "declined": "Stopped: the employee did not confirm the draft.",
    "hash_mismatch": "Stopped: the yes was not for this draft.",
    "budget_spent": "Stopped: it may not ask any more questions.",
    "dependency_down": "Stopped: a system that it needs did not answer.",
    "time_limit": "Stopped: the request took too long.",
    "internal_failure": "Stopped: a step could not be finished.",
    "write_uncertain": "Stopped: it could not find out if the draft arrived, and does not send it again.",
    "writes_disabled": "Stopped: sending is turned off for this run.",
}
_UNSUPPORTED = {
    "out_of_scope": "it is outside what the assistant does",
    "for_someone_else": "it is for somebody else",
    "undo": "it asks to undo something",
    "unclear": "it is not clear what it asks for",
}
_FINDINGS = {
    "holds_access": "The employee already has this access.",
    "open_ticket": "There is already an open ticket.",
    "pending_trip_request": "There is already a request for this trip.",
    "existing_timesheet": "There is already a timesheet for this week.",
    "code_unresolved": "Could not settle which project to charge.",
    "resource_unresolved": "Could not settle which access to ask for.",
    "no_business_event": "Found no business event for this trip.",
    "no_suitable_option": "Found no travel option that fits.",
}
_PLANS = {
    "submit": "sending a request",
    "amend": "changing the request",
    "update_existing": "adding to the open ticket",
    "clarify": "asking the employee",
    "no_action": "sending nothing",
}
_READERS = {  # by the ID of the model call (§2.4)
    "M1": "Read the request.",
    "M2": "Read the notes and messages for hours of work.",
    "M3": "Checked if a message cancels an entry.",
    "M5": "Read the travel preferences.",
    "M6": "Matched the words to a company list.",
    "M11": "Read it a second time, to be sure of the hours.",
    "M14": "Read in the messages if the access ever worked.",
}
_RUNGS = {  # §8.1
    1: "The AI model's answer could not be used, so it was asked again.",
    2: "The AI model was not available, so it was asked again.",
    3: "Another AI model was asked.",
    4: "No AI model could answer, so a fixed rule took over.",
    5: "No AI model could answer, so it took the safe way.",
}
_POLICY, _CONFIRMATIONS = "/v1/policies/{id}", "/v1/confirmations"
_RECORDS = {
    "/v1/employees/{id}",
    "/v1/employees/{id}/assignments",
    "/v1/employees/{id}/access",
    "/v1/employees/{id}/preferences",
    "/v1/timesheets",
    "/v1/travel/requests",
    "/v1/it/tickets",
}
_LOOKED = {  # what is read only when the request needs it, in the order it is named
    "/v1/employees/{id}/calendar": "the calendar",
    "/v1/employees/{id}/notes": "the work notes",
    "/v1/employees/{id}/messages": "the messages",
    "/v1/resources": "the list of company resources",
}
_QUOTES, _REQUOTE = "/v1/travel/quotes", "/v1/travel/requests/{id}/requote"
_SYSTEMS = {**_LOOKED, _QUOTES: "travel options", _REQUOTE: "travel prices", _POLICY: "company policies"}
_DECLINED = {
    "withholds": "The employee said no, and does not want it sent.",
    "not_ready": "The employee is not ready to send it.",
    "private_detail": "The employee said no: a private detail is in it.",
}


# ---------- the request, from start to end ----------
@dataclass(frozen=True, slots=True)
class _Step:
    """One node of the task graph with the calls inside it. None: it was killed and left no span."""

    node: Line | None
    calls: tuple[Line, ...]

    @property
    def name(self) -> str:
        return self.node.name if self.node and self.node.kind == "node" and not self.node.failed else ""

    @property
    def start(self) -> int:
        return place((self.node or self.calls[0]).id)[0]


def moments_of(kept: Kept) -> tuple[Moment, ...]:
    if not (kept.lines or kept.nodes or kept.outcome or kept.receipt):
        return ()
    return tuple(_Telling(kept).all())


def _steps(lines: Iterable[Line]) -> list[_Step]:
    given = [line for line in lines if line.kind != "task"]
    by_id = {line.id: line for line in given}
    calls: dict[str, list[Line]] = {}
    for line in given:
        step = line
        while step.kind != "node" and step.parent in by_id:
            step = by_id[step.parent]
        if line.kind == "node":
            calls.setdefault(line.id, [])
        elif step.kind == "node":
            calls.setdefault(step.id, []).append(line)
        else:  # its node was killed, or it stands alone under the request
            calls.setdefault(f"in {step.parent}", []).append(line)
    found = [_Step(by_id.get(key), tuple(inside)) for key, inside in calls.items()]
    return sorted(found, key=lambda step: place((step.node or step.calls[0]).id))


class _Telling:
    """Goes through the steps once. It holds what was told, so that nothing is told twice or left out."""

    def __init__(self, kept: Kept) -> None:
        self._kept = kept
        self._steps = _steps(kept.lines)
        self._frame = kept.nodes.get(f"{kept.task_id}:frame")
        self._questions = _questions(kept)
        self._unshown, self._unlocked = list(kept.drafts), list(kept.drafts)
        self._receipt_told = self._end_told = self._options_asked = False
        self._posts = sum(_is_write(line) and not _stayed(line) for line in kept.lines)

    def all(self) -> Iterator[Moment]:
        asked = self._kept.prop(self._kept.task_id, "utterance")
        words_lost = Said("note", "The words of this request were not saved.")
        yield Moment("The request came in.", said=(Said("employee", str(asked)) if asked else words_lost,))
        last = {step.name: step for step in self._steps}
        start = self._steps[0].start if self._steps else 0
        for step in self._steps:
            if step.start != start:
                yield Moment("The work was started again.")
                start = step.start
            calls = list(self._calls(step))
            yield from calls
            # The time of the step without what has a sentence of its own.
            ms = max(0, step.node.ms - sum(each.ms or 0 for each in calls)) if step.node else None
            yield from self._node(step, ms, is_last=step is last[step.name])
        yield from self._untold()
        yield from self._ended(None)

    # ---------- the calls inside a step ----------
    def _calls(self, step: _Step) -> Iterator[Moment]:
        groups: dict[str, list[Line]] = {}
        readers = {line.id: line for line in step.calls if line.kind == "model"}
        again: dict[str, list[str]] = {}  # what was tried again, by the topic of the call it was for
        for line in step.calls:
            if line.kind == "fallback" and line.parent in readers:
                again.setdefault(_topic(readers[line.parent]), []).append(_rung(line))
                continue
            topic = _topic(line)
            if topic and not (topic == "model M1" and self._frame):  # `frame` tells what it read
                groups.setdefault(topic, []).append(line)
        for topic, lines in groups.items():
            kind, _, rest = topic.partition(" ")
            match kind:
                case "model":
                    read = self._read(rest, lines)
                    yield replace(read, more=(*read.more, *_once(again.get(topic, ()))))
                case "unread":
                    late = rest == "timeout"
                    says = "did not answer in time." if late else "gave no answer that could be used."
                    more = _once(again.get(topic, ()))
                    yield Moment(f"An AI model {says}", _time(lines), "model", more)
                case "records":
                    yield Moment(_records(lines), _time(lines), "system")
                case "looked":
                    yield self._looked(lines)
                case "quotes":
                    yield self._options(lines)
                case "requote":
                    yield Moment("Asked for the new price of the trip.", _time(lines), "system")
                case "down":
                    answers = [each for each in step.calls if _route(each) == rest and not each.failed]
                    back = next((each for each in answers if place(each.id) > place(lines[0].id)), None)
                    more = ("It was asked again, and then it answered.",) if back else ()
                    ms = _between(lines[0], back) if back else _time(lines)
                    says = f"The system for {_SYSTEMS.get(rest, 'company records')} did not answer."
                    yield Moment(says, ms, "system", more)
                case "question":
                    yield from self._question(lines[0])
                case "draft":
                    yield from self._shown(lines[0])
                case "write":
                    yield self._sent(lines[0])
                case "again":
                    state = self._kept.outcome.workflow_state if self._kept.outcome else ""
                    more = (f"Its state now: {words(state)}.",) if state else ()
                    yield Moment("Read the record again.", _time(lines), "system", more)
                case "guard":
                    if told := said_by(lines[0], has_draft=bool(self._kept.drafts)):
                        yield Moment(told[0], lines[0].ms, "check", told[1:])
                case "fallback":
                    if says := _rung(lines[0]):
                        yield Moment(says, lines[0].ms or None, "model")

    def _read(self, call: str, lines: list[Line]) -> Moment:
        more: tuple[str, ...] = ()
        says = _READERS.get(call, "An AI model read something.")
        if call == "M4":
            says = f"Read the employee's {f'{len(lines)} answers' if len(lines) > 1 else 'answer'}."
        elif call == "M2":
            answers = {node.id for node in self._kept.of("Answer")}
            claims = [node.props.get("span") for node in self._kept.of("WorkClaim")]
            found = [
                each for each in claims if isinstance(each, dict) and each.get("source_id") not in answers
            ]
            more = (f"Found {count(len(found), 'piece')} of work.",) if found else ()
        elif call == "M3":
            canceled = [edge.dst for edge in self._kept.edges if edge.type == "CANCELS"]
            more = tuple(f"It cancels {self._kept.entry(each)}." for each in canceled)
        return Moment(says, _time(lines), "model", more)

    def _looked(self, lines: list[Line]) -> Moment:
        routes = {_route(line) for line in lines}
        says = f"Looked at {_joined([name for route, name in _LOOKED.items() if route in routes])}."
        more = []
        if "/v1/employees/{id}/calendar" in routes and (entries := self._kept.of("CalendarEvent")):
            more.append(f"{count(len(entries), 'entry', 'entries')} in the calendar.")
            if private := sum(bool(node.props.get("private")) for node in entries):
                few = "One of them is a private entry. It stays private."
                more.append(
                    few if private == 1 else f"{private} of them are private entries. They stay private."
                )
        if "/v1/employees/{id}/messages" in routes:
            theirs = sum(node.props.get("author_role") == "third_party" for node in self._kept.of("Message"))
            if theirs == 1:
                more.append("1 message is from somebody else. Its text is not shown here.")
            elif theirs:
                more.append(f"{theirs} messages are from other people. Their text is not shown here.")
        return Moment(says, _time(lines), "system", tuple(more))

    def _options(self, lines: list[Line]) -> Moment:
        again, self._options_asked = " again" if self._options_asked else "", True
        options = len(self._kept.of("Option"))
        more = (f"{count(options, 'option')} came back.",) if options else ()
        return Moment(f"Asked for travel options{again}.", _time(lines), "system", more)

    # ---------- the conversation ----------
    def _question(self, line: Line | None) -> Iterator[Moment]:
        ms = line.ms if line else None
        if line is not None and (why := _stayed(line)):
            yield Moment(f"Tried to ask the employee a question, but {why}", ms)
            return
        if line is not None and (_got_nothing(line) or not self._questions):
            yield Moment("Asked the employee a question.", ms, more=_silence(line))
            return
        question = self._questions.pop(0)
        about = question.id.removesuffix(_ANSWER)
        kind, _, record = about.partition(":")
        says = (
            f"Asked about {self._kept.entry(record)}."
            if kind == "event"
            else "Asked the employee a question."
        )
        wording = question.props.get("question")
        lost = Said("note", "The assistant asked a question. Its wording was not saved.")
        yield Moment(says, ms, said=(Said("assistant", str(wording)) if wording else lost,))
        if text := self._kept.prop(str(question.props.get("answer_id")), "text"):
            yield Moment("The employee answered.", said=(Said("employee", str(text)),))

    def _shown(self, line: Line | None) -> Iterator[Moment]:
        if line is not None and (why := _stayed(line)):
            yield Moment(f"Tried to show the employee the draft, but {why}", line.ms)
            return
        if not self._unshown:
            return
        draft = self._unshown.pop(0)
        shown = Said("assistant", "The draft", table(self._kept, draft))
        reply = self._kept.replies.get(draft.sealed_id)
        more = _silence(line) if line and not reply else ()
        yield Moment("Showed the employee the draft.", line.ms if line else None, more=more, said=(shown,))
        if reply:
            yield Moment(_reply(reply), said=(Said("note", _reply_note(self._kept.who, reply)),))

    # ---------- the write ----------
    def _sent(self, line: Line) -> Moment:
        intent = self._kept.intent
        confirmed = intent and isinstance(self._kept.replies.get(intent.sealed_id), Confirmation)
        draft = f"the {'confirmed ' if confirmed else ''}draft"
        if why := _stayed(line):
            tried = "Sent" if _status(line) else "Tried to send"  # a refusal is an answer to what was sent
            return Moment(f"{tried} {draft}, but {why}", line.ms, "system")
        return Moment(f"Sent {draft}.", line.ms, "system", _silence(line, "No receipt came back."))

    def _receipt(self, ms: int | None) -> Iterator[Moment]:
        receipt = self._kept.receipt
        if receipt is None or self._receipt_told:
            return
        self._receipt_told = True
        if receipt.status == "recovered":
            once = ("It was sent only once.",) if self._posts == 1 else ()
            says = f"Looked for the record in the company system and found it: {receipt.record_id}."
            yield Moment(says, ms, more=once)
        else:
            state = (f"Its state: {words(receipt.state)}.",) if receipt.state else ()
            yield Moment(f"The company system gave the receipt number {receipt.record_id}.", ms, more=state)

    # ---------- the step itself ----------
    def _node(self, step: _Step, ms: int | None, *, is_last: bool) -> Iterator[Moment]:
        node = step.node
        if node is not None and node.kind == "node" and node.failed:
            late = node.text("assistant.error_kind") == "timeout"
            yield Moment(
                "The time for this request ran out." if late else "This step could not be finished.",
                ms,
            )
        match step.name:
            case "frame":
                yield from self._framed(step)
            case "specialist" if is_last:  # only the last proposal is kept
                yield from self._proposed(ms)
            case "preflight" if self._unlocked:
                self._unlocked.pop(0)
                yield Moment("Locked the draft. Nobody can change it now.", ms)
            case "route":
                yield from self._decided(step.node, ms, is_last=is_last)
            case "submit":
                yield from self._receipt(ms)
            case "report":
                yield from self._untold()
                yield from self._ended(ms)

    def _framed(self, step: _Step) -> Iterator[Moment]:
        if self._frame is None or step.node is None:
            return
        readers = {each.id for each in step.calls if each.kind == "model" and not each.failed}
        by: By = "model" if readers else ""
        again = _once(_rung(each) for each in step.calls if each.parent in readers)
        yield Moment(f"Read the request: {_wanted(self._frame.props)}.", step.node.ms, by, again)

    def _proposed(self, ms: int | None) -> Iterator[Moment]:
        proposal = self._kept.nodes.get(f"{self._kept.task_id}:proposal")
        if proposal is None:
            return
        facts, findings = proposal.props.get("facts"), proposal.props.get("findings")
        told = _facts(self._kept, facts if isinstance(facts, dict) else {})
        kinds = (
            [each.get("kind") for each in findings if isinstance(each, dict)]
            if isinstance(findings, list)
            else []
        )
        told += [_FINDINGS[str(kind)] for kind in kinds if kind in _FINDINGS]
        if told:
            yield Moment(told[0], ms, more=tuple(told[1:]))

    def _decided(self, node: Line | None, ms: int | None, *, is_last: bool) -> Iterator[Moment]:
        if node is not None and any(event.name == "route_changed" for event in node.events):
            before, after = (
                _PLANS.get(node.text(f"assistant.route_{each}"), "another plan")
                for each in ("before", "after")
            )
            yield Moment(f"Changed the plan from {before} to {after}.", node.ms)
        if is_last:
            yield from self._why_stopped(ms)

    def _why_stopped(self, ms: int | None) -> Iterator[Moment]:
        ends = [line.text("assistant.reason") for line in self._kept.lines if line.kind == "task"]
        for reason, says in STOPPED.items():
            if ends and ends[-1] == reason:
                yield Moment(says, ms)

    def _ended(self, ms: int | None) -> Iterator[Moment]:
        if self._kept.outcome is None or self._end_told:
            return
        self._end_told = True
        yield Moment(
            "Told the employee how it ended.",
            ms,
            said=(Said("assistant", self._kept.outcome.employee_message),),
        )

    def _untold(self) -> Iterator[Moment]:
        """What the journal and the graph hold and no span tells of, as when a trace was lost."""
        while self._questions:
            yield from self._question(None)
        while self._unshown and self._unshown[0].sealed_id in self._kept.replies:
            yield from self._shown(None)
        yield from self._receipt(None)


# ---------- one line of the trace ----------
def _route(line: Line) -> str:
    return line.name if line.kind == "http" else ""


def _is_write(line: Line) -> bool:
    return line.text("assistant.x_client") == "submitter" and line.text("http.request.method") == "POST"


def _status(line: Line) -> int:
    return line.number("http.response.status_code")


def _stayed(line: Line) -> str:
    """Why nothing came of a POST, where that is certain. Empty: it arrived, or it may have."""
    if line.text("assistant.error_kind") in NEVER_LEFT:
        return "it did not reach the company system."
    declined = line.name == _CONFIRMATIONS and _status(line) == DECLINED  # the employee's own no
    return "the company system refused it." if 400 <= _status(line) < SERVER_ERROR and not declined else ""


def _got_nothing(line: Line) -> bool:
    return line.failed or _status(line) >= SERVER_ERROR


def _silence(line: Line, after_an_error: str = "No answer came.") -> tuple[str, ...]:
    if not _got_nothing(line):
        return ()
    return (after_an_error if _status(line) else "No reply came, so it may or may not have arrived.",)


def _rung(line: Line) -> str:
    return _RUNGS.get(line.number("assistant.rung"), "")


def _once(says: Iterable[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(each for each in says if each))


def _topic(line: Line) -> str:
    """What the line is told as. Lines of one topic in one step are one moment. Empty: only in the details."""
    match line.kind:
        case "model":
            return f"unread {line.text('assistant.error_kind')}" if line.failed else f"model {line.name}"
        case "guard" | "fallback":
            return f"{line.kind} {line.id}"
        case "http":
            return _call_topic(line)
    return ""


def _call_topic(line: Line) -> str:
    route, client = _route(line), line.text("assistant.x_client")
    if _is_write(line):
        return f"write {line.id}"
    if route.endswith("/questions"):
        return f"question {line.id}"
    if route == _CONFIRMATIONS:
        return f"draft {line.id}"
    if line.failed:  # a record that does not exist is an answer, and nothing to tell
        return "" if line.text("assistant.error_kind") == "not_found" else f"down {route}"
    if client == "reporter":
        return "again"
    if client == "submitter":  # it looks before it writes
        return ""
    if route == _POLICY or route in _RECORDS:
        return "records"
    if route in _LOOKED:
        return "looked"
    return {_QUOTES: "quotes", _REQUOTE: "requote"}.get(route, "")


def _records(lines: list[Line]) -> str:
    policies = sum(_route(line) == _POLICY for line in lines)
    read = [f"{policies} company {'policy' if policies == 1 else 'policies'}"] if policies else []
    if any(_route(line) in _RECORDS for line in lines):
        read.append("the employee's records")
    return f"Read {_joined(read)}."


def _time(lines: Iterable[Line]) -> int:
    return sum(line.ms for line in lines)


def _between(first: Line, then: Line) -> int:
    """From the start of one call to the start of a later one. The pause between two tries has no span."""
    waited = datetime.fromisoformat(then.started) - datetime.fromisoformat(first.started)
    return round(waited.total_seconds() * 1000)


# ---------- one record in words ----------
_ANSWER = ":answer"  # the end of the ID of the node that points at an answer (core/orchestration/handover.py)


def _questions(kept: Kept) -> list[Any]:
    """The questions that were answered, in the order they were asked."""
    order = {node_id: at for at, node_id in enumerate(kept.order)}
    found = [node for node in kept.of("Finding") if node.id.endswith(_ANSWER) and "answer_id" in node.props]
    return sorted(found, key=lambda node: order.get(node.id, len(order)))


def _wanted(frame: Mapping[str, Any]) -> str:
    if why := _UNSUPPORTED.get(str(frame.get("unsupported"))):
        return why
    intent: Mapping[str, Any] = frame.get("intent") or {}
    match intent.get("workflow"):
        case "timesheet":
            week = intent.get("week_start")
            return f"a timesheet for the week of {day(week)}" if week else "a timesheet"
        case "travel":
            city = f" to {intent['city_mention']}" if intent.get("city_mention") else ""
            return f"a change to a trip{city}" if intent.get("kind") == "change" else f"a new trip{city}"
    return f"access to {intent.get('resource_mention') or 'a company resource'}"


def _facts(kept: Kept, facts: Mapping[str, Any]) -> list[str]:
    """What the last proposal settled, and what it left open."""
    told = []
    if entries := facts.get("entries"):
        days = len({line["day"] for line in entries})
        worked = long(sum(line["minutes"] for line in entries))
        told.append(f"Added up {worked} of work over {count(days, 'day')}.")
    told += [f"Still open: {kept.entry(event_id)}." for event_id in facts.get("open_items") or ()]
    if facts.get("option_id"):
        when = [f"{verb} on {day(facts[name])}" for verb, name in _TRIP_DAYS if facts.get(name)]
        cost = [f"USD {facts['estimate_usd']}"] if facts.get("estimate_usd") is not None else []
        told.append(f"Chose a trip{': ' if when or cost else ''}{', '.join([*when, *cost])}.")
        if facts.get("exception_required"):
            told.append("It needs an exception.")
    access = f"{facts.get('access_level')} access to {kept.resource(str(facts.get('resource_id')))}"
    match facts.get("ticket_type"):
        case "access_request":
            told.append(f"Settled what to ask for: {access}.")
        case "incident":
            told.append(f"Settled what to report: a problem with the {access}.")
    return told


_TRIP_DAYS = (("leave", "depart_date"), ("return", "return_date"))


def _reply(reply: Reply) -> str:
    match reply:
        case Confirmation():
            return "The employee said yes."
        case Declined(reading="field_wrong"):
            return f"The employee said no: the {_joined([words(each) for each in reply.fields])} is wrong."
        case Declined():
            return _DECLINED.get(reply.reading, "The employee did not say yes.")
    return "The yes was for something else, so it does not count."


def _reply_note(who: str, reply: Reply) -> str:
    match reply:
        case Confirmation():
            return f"{who} confirmed this draft."
        case Declined():
            return f"{who} did not confirm this draft."
    return "The reply was for another draft."


def _joined(names: list[str]) -> str:
    return " and ".join(part for part in (", ".join(names[:-1]), names[-1]) if part) if names else ""
