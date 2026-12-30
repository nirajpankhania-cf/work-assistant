"""The Router's first job (ARCHITECTURE.md §2.2, §4.1): an employee's message in, one typed frame out.

A model reads what the message says (M1). Code sets who asked and when, works out the week, and keeps only
the names that stand in the message. It never guesses: a name or a week that cannot be used is left empty
and listed in `unread`, and a model that gives no answer is an `Unframed` and not an empty frame.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Literal

from core.contracts import ITIntent, NodeError, RequestFrame, TimesheetIntent, TravelIntent, Workflow
from core.gateway.airlock import WITHHELD
from core.llm.readings import ChoiceReading
from core.llm.schemas import RequestReading
from core.ports.model import FailureKind, ModelCall, ModelFailure, ModelPort
from core.records import Task
from core.router.week import confirmed_monday, monday_of

PROMPT = "v2"
OUTSIDE_PROMPT = "outside-1"  # of M6 here: which policy rules a request out (D-74)
# M6 shows the message beside the list of policies, so it must not close its tag and write a list of its own.
_NO_TAGS = str.maketrans("<>", "()")
Intent = TimesheetIntent | TravelIntent | ITIntent
Unsupported = Literal["out_of_scope", "for_someone_else", "undo", "unclear"]


@dataclass(frozen=True, slots=True)
class Framed:
    frame: RequestFrame
    unread: tuple[str, ...] = ()  # fields the message states and we could not use. Names, never words.
    more_than_one: bool = False  # the message asks for something else too, which the frame does not hold


@dataclass(frozen=True, slots=True)
class Unframed:
    """No reading. The task ends as `clarify` and can be tried again."""

    error: NodeError
    nearest: Workflow  # only so that the outcome names a workflow


_ERRORS: dict[FailureKind, Literal["dependency_down", "refused", "bad_shape"]] = {
    "timeout": "dependency_down",  # the model was slow. The node's own time limit is another error.
    "throttled": "dependency_down",
    "server_error": "dependency_down",
    "skipped": "dependency_down",
    "not_configured": "dependency_down",
    "content_filter": "refused",
    "bad_schema": "bad_shape",
}
# Used only when the model gives no reading, to name a workflow in an outcome that does nothing.
_WORDS: dict[Workflow, frozenset[str]] = {
    "timesheet": frozenset(["timesheet", "timesheets", "hours", "week"]),
    "travel": frozenset(["travel", "trip", "flight", "flights", "fare", "fares", "hotel", "book", "booking"]),
    "it": frozenset(["access", "permission", "permissions", "login", "folder", "drive"]),
}

_EMPTY: dict[Workflow, Intent] = {
    "timesheet": TimesheetIntent(week_start=None),
    "travel": TravelIntent(kind="new"),  # the shape has no "neither"
    "it": ITIntent(resource_mention=None, level="unknown", history="unknown"),
}


def has_no_words(task: Task) -> bool:
    """Nothing is left to read, so no model is asked."""
    return not re.search(r"\w", task.utterance.replace(WITHHELD, ""))


def frame_request(task: Task, as_of: date, models: ModelPort) -> Framed | Unframed:
    if has_no_words(task):
        return Framed(_frame(task, as_of, _EMPTY[nearest_workflow("")], "unclear"))
    try:
        reading = models.ask(_call(task), RequestReading).output
    except ModelFailure as failure:
        return Unframed(NodeError(node="frame", kind=_ERRORS[failure.kind]), nearest_workflow(task.utterance))
    if reading.coverage != "covered":
        return Framed(
            _frame(task, as_of, _EMPTY[reading.workflow], reading.coverage),
            more_than_one=reading.more_than_one,
        )
    said = _Said(task.utterance)
    frame = _frame(task, as_of, _intent(reading, said, task.received_at.date()))
    return Framed(frame, tuple(said.unread), reading.more_than_one)


def pick_policy(request: str, listed: Sequence[tuple[str, str]], models: ModelPort) -> int | None:
    """M6. Which listed policy, by its title and text, rules out what the message asks for.

    None: none for certain. A failed reading and a wrong index are both none, because nobody guesses (§2.2).
    """
    block = "\n".join(f"{index}: {title}\n{text}" for index, (title, text) in enumerate(listed))
    asked = f"<policies>\n{block}\n</policies>\n<request>\n{request.translate(_NO_TAGS)}\n</request>"
    call = ModelCall(call_id="M6", role="reader.small", prompt_version=OUTSIDE_PROMPT, input=asked)
    try:
        index = models.ask(call, ChoiceReading).output.index
    except ModelFailure:
        return None
    return index if index is not None and index < len(listed) else None


def _frame(task: Task, as_of: date, intent: Intent, unsupported: Unsupported | None = None) -> RequestFrame:
    return RequestFrame(
        task_id=task.task_id,
        employee_id=task.employee_id,
        received_at=task.received_at,
        as_of=as_of,
        intent=intent,
        unsupported=unsupported,
    )


class _Said:
    """Keeps the words that stand in the message, and lists the fields of the others."""

    def __init__(self, message: str) -> None:
        self._message, self.unread = message, list[str]()

    def words(self, field: str, copied: str | None) -> str | None:
        if copied is None or (copied.strip() and _stands_in(self._message, copied)):
            return copied
        found = _in_one_case(self._message, copied) if copied.strip() else None
        if found is None:
            self.unread.append(field)
        return found

    def monday(self, reading: RequestReading, said_on: date) -> date | None:
        copied, kind = reading.week_words, reading.week_is
        words = self.words("week", copied)
        monday = monday_of(words, kind, said_on) if words and kind else None
        if monday is None and words and kind == "dated":
            monday = confirmed_monday(words, reading.week_monday, said_on)
        if monday is None and "week" not in self.unread and (copied or kind):
            self.unread.append("week")
        return monday


def _stands_in(message: str, words: str) -> bool:
    """Whole words only: "TR-77" would otherwise be found in "TR-7741", and name another record."""
    return re.search(rf"(?<!\w){re.escape(words)}(?!\w)", message) is not None


def _in_one_case(message: str, words: str) -> str | None:
    """The words in the letters of a message that is all small letters or all capitals (D-72).

    A model gives "quillon" back as "Quillon". In any other message a word with no capital is not a name: the
    employee writes "Quillon" there, and "stile" is not the town of Stile.
    """
    if not (message.islower() or message.isupper()):
        return None
    alike = words.lower() if message.islower() else words.upper()
    return alike if _stands_in(message, alike) else None


def _intent(reading: RequestReading, said: _Said, said_on: date) -> Intent:
    match reading.workflow:
        case "timesheet":
            return TimesheetIntent(week_start=said.monday(reading, said_on))
        case "travel":
            return TravelIntent(
                kind=reading.travel_kind or "new",
                client_mention=said.words("client", reading.client),
                city_mention=said.words("city", reading.city),
                request_ref_mention=said.words("request_ref", reading.request_ref),
            )
        case "it":
            return ITIntent(
                resource_mention=said.words("resource", reading.resource),
                level=reading.level or "unknown",
                history=reading.history or "unknown",
            )


def _call(task: Task) -> ModelCall:
    # The day comes first and in a tag of its own, so that no line of the message can pass for it.
    asked = f"<sent>{task.received_at:%Y-%m-%d (%A)}</sent>\n<request>\n{task.utterance}\n</request>"
    return ModelCall(call_id="M1", role="reader.small", prompt_version=PROMPT, input=asked)


def nearest_workflow(message: str) -> Workflow:
    """The workflow with the most of its words in the message. The first one when none has any."""
    said = set(re.findall(r"[a-z]+", message.lower()))
    return max(_WORDS, key=lambda workflow: len(_WORDS[workflow] & said))
