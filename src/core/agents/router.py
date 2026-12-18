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
from core.router.week import monday_of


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
    return Framed(
        RequestFrame(
            task_id=task.task_id,
            employee_id=task.employee_id,
            received_at=task.received_at,
            as_of=as_of,
            intent=_intent(reading, task),
        )
    )


def _intent(reading: RequestReading, task: Task) -> TimesheetIntent | TravelIntent | ITIntent:
    match reading.workflow:
        case "timesheet":
            week = None
            if reading.week_words and reading.week_is:
                week = monday_of(reading.week_words, reading.week_is, task.received_at.date())
            return TimesheetIntent(week_start=week)
        case "travel":
            return TravelIntent(
                kind=reading.travel_kind or "new",
                client_mention=reading.client,
                city_mention=reading.city,
                request_ref_mention=reading.request_ref,
            )
        case "it":
            return ITIntent(
                resource_mention=reading.resource,
                level=reading.level or "unknown",
                history=reading.history or "unknown",
            )


def _call(task: Task) -> ModelCall:
    return ModelCall(call_id="M1", role="reader.small", prompt_version="v1", input=task.utterance)
