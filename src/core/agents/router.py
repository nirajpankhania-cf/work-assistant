"""The Router's first job (ARCHITECTURE.md §2.2, §4.1): an employee's message in, one typed frame out.

A model reads what the message says (M1). Code sets who asked and when, works out the week, and keeps only
the names that stand in the message. It never guesses: a name or a week that cannot be used is left empty
and listed in `unread`, and a model that gives no answer is an `Unframed` and not an empty frame.
"""

from dataclasses import dataclass
from datetime import date

from core.contracts import NodeError, RequestFrame, Workflow
from core.ports.model import ModelPort
from core.records import Task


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
    raise NotImplementedError
