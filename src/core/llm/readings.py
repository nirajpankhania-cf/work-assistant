"""What a reader model may say (ARCHITECTURE.md §2.2). Flat shapes: the deployments refuse a tagged union.

No shape here holds an author, an employee ID or a source ID. Code fills those in (D-04, D-20), and turns
a reading into the frozen fact of `core.contracts` only after its checks have passed.
"""

from datetime import time
from typing import Literal, Self

from pydantic import model_validator

from core.contracts import Count, History, Minutes, Shape, Text, WorkCategory, require


class WorkReading(Shape):
    """M2: one piece of work a note or the employee's own message states."""

    quote: Text  # the words that state it, with exactly one amount of time
    minutes: Minutes
    category: WorkCategory
    project_mention: Text | None
    destination_mention: Text | None
    another_day: bool  # the text puts this work on a day other than its source's


class WorkReadings(Shape):
    claims: tuple[WorkReading, ...]


class CancelReading(Shape):
    """M3: all that an organizer's message can say. No field for hours, codes or actions (§5.3)."""

    kind: Literal["cancellation", "none"]
    event_index: Count | None  # a position in the list of that organizer's events


class AnswerReading(Shape):
    """M4: one thing an answer about a calendar entry states."""

    disposition: Literal["work", "same_session", "no_work", "undecided", "generic"]
    minutes: Minutes | None
    category: WorkCategory | None
    project_mention: Text | None
    quote: Text


class AnswerReadings(Shape):
    facts: tuple[AnswerReading, ...]


class ChoiceReading(Shape):
    """M6: which entry of a closed list some words mean. Null for none of them, or for more than one."""

    index: Count | None


class LimitReading(Shape):
    """M5: one limit that a flight has to keep. Only a limit of another kind has no clock time."""

    kind: Literal["earliest_departure", "latest_arrival", "other"]
    time: time | None
    quote: Text

    @model_validator(mode="after")
    def _a_clock_limit_has_a_time(self) -> Self:
        require((self.kind == "other") == (self.time is None), "time: null for other, and only then")
        return self


class PreferenceReading(Shape):
    prefer_refundable: bool
    limits: tuple[LimitReading, ...]


class CutPreferenceReading(PreferenceReading):
    """M5 for a note from which the airlock cut something. The two answers more only serve its citation, so
    neither is held against the rest (D-73)."""

    refundable_quote: str | None  # the words for or against a refundable fare
    secret_left: bool  # whether anything left in the note can be a piece of a secret


class HistoryReading(Shape):
    """M14: what the employee's own texts say about their access so far."""

    history: History
    text: Count | None  # the position of the text that says it
    quote: Text | None

    @model_validator(mode="after")
    def _only_unknown_has_no_words(self) -> Self:
        stated = (self.text is not None, self.quote is not None)
        require(stated == (self.history != "unknown",) * 2, "text and quote: null for unknown, and only then")
        return self
