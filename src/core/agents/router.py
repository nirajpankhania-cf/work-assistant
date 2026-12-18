"""The Router's first job (ARCHITECTURE.md §2.2, §4.1): an employee's message in, one typed frame out.

A model reads what the message says (M1). Code sets who asked and when, works out the week, and keeps only
the names that stand in the message. It never guesses: a name or a week that cannot be used is left empty
and listed in `unread`, and a model that gives no answer is an `Unframed` and not an empty frame.
"""

from dataclasses import dataclass
from datetime import date

from core.contracts import ITIntent, NodeError, RequestFrame, TimesheetIntent, TravelIntent, Workflow
from core.llm.schemas import RequestReading
from core.ports.model import ModelCall, ModelPort
from core.records import Task
from core.router.week import WeekKind, monday_of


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


def frame_request(task: Task, as_of: date, models: ModelPort) -> Framed | Unframed:
    reading = models.ask(_call(task), RequestReading).output
    said = _Said(task.utterance)
    frame = RequestFrame(
        task_id=task.task_id,
        employee_id=task.employee_id,
        received_at=task.received_at,
        as_of=as_of,
        intent=_intent(reading, said, task.received_at.date()),
    )
    return Framed(frame, tuple(said.unread))


class _Said:
    """Keeps the words that stand in the message, exactly as copied, and lists the fields of the others."""

    def __init__(self, message: str) -> None:
        self._message, self.unread = message, list[str]()

    def words(self, field: str, copied: str | None) -> str | None:
        if copied is None or (copied.strip() and copied in self._message):
            return copied
        self.unread.append(field)
        return None

    def monday(self, copied: str | None, kind: WeekKind | None, said_on: date) -> date | None:
        words = self.words("week", copied)
        if words is None:
            return None
        monday = monday_of(words, kind, said_on) if kind else None
        if monday is None:
            self.unread.append("week")
        return monday


def _intent(reading: RequestReading, said: _Said, said_on: date) -> TimesheetIntent | TravelIntent | ITIntent:
    match reading.workflow:
        case "timesheet":
            return TimesheetIntent(week_start=said.monday(reading.week_words, reading.week_is, said_on))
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
    return ModelCall(call_id="M1", role="reader.small", prompt_version="v1", input=task.utterance)
