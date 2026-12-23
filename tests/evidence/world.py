"""One invented week, the fakes that serve it and a look at the graph file with nothing in front of it."""

import copy
import sqlite3
from collections.abc import Callable, Sequence
from datetime import date
from pathlib import Path
from typing import Any

from pydantic import JsonValue

from core.agents.evidence import WeekEvidence, read_week
from core.contracts import Shape
from core.graph.sqlite_store import SqliteGraphStore
from core.ports.model import ModelCall, ModelFailure, ModelReply
from core.ports.service import ServiceFailure, ServiceRead, ServiceReader

TASK, EMPLOYEE = "T-7001", "E-7001"
OWN_ADDRESS = "pat.rowe@home.example"
MONDAY, FRIDAY = date(2031, 3, 3), date(2031, 3, 7)
Json = dict[str, Any]
Row = tuple[Any, ...]


def note(note_id: str, day: str, text: str) -> Json:
    return {"note_id": note_id, "employee_id": EMPLOYEE, "day": day, "text": text}


def own_message(msg_id: str, sent_at: str, text: str) -> Json:
    """As the airlock delivers the employee's own message."""
    return {
        "msg_id": msg_id,
        "sent_at": sent_at,
        "sender": OWN_ADDRESS,
        "author_role": "employee",
        "text": text,
    }


def their_message(msg_id: str, sent_at: str, sender: str) -> Json:
    """As the airlock delivers anyone else's message: no text."""
    return {
        "msg_id": msg_id,
        "sent_at": sent_at,
        "sender": sender,
        "author_role": "third_party",
        "text": None,
    }


def event(event_id: str, day: str, organizer: str, title: str = "Review", start: str = "13:00") -> Json:
    return {
        "event_id": event_id,
        "day": day,
        "start": start,
        "end": "15:00",
        "private": False,
        "response": "accepted",
        "status": "confirmed",
        "title": title,
        "location": None,
        "organizer": organizer,
        "attendees": [OWN_ADDRESS],
    }


class Week:
    """The three reads of a week, as the gateway would answer them. Any other read fails the test."""

    def __init__(
        self, notes: Sequence[Json] = (), messages: Sequence[Json] = (), events: Sequence[Json] = ()
    ) -> None:
        self._rows: dict[str, tuple[str, list[Any]]] = {
            "/v1/employees/{id}/calendar": ("events", list(events)),
            "/v1/employees/{id}/notes": ("notes", list(notes)),
            "/v1/employees/{id}/messages": ("messages", list(messages)),
        }
        self.calls: list[ServiceRead] = []

    def read(self, call: ServiceRead) -> dict[str, JsonValue]:
        self.calls.append(call)
        if call.route not in self._rows:
            raise AssertionError(f"the week was not prepared for {call.route}")
        key, rows = self._rows[call.route]
        body: dict[str, JsonValue] = {"employee_id": EMPLOYEE, key: copy.deepcopy(rows)}
        return body


class FailingWeek:
    """A service that answers no read."""

    def read(self, call: ServiceRead) -> dict[str, JsonValue]:
        raise ServiceFailure("unavailable")


class ScriptedModel:
    """Gives its replies in order and keeps each call. One call too many fails the test."""

    def __init__(self, *replies: Shape | ModelFailure) -> None:
        self._replies = list(replies)
        self.calls: list[ModelCall] = []

    def ask[OutputT: Shape](self, call: ModelCall, output: type[OutputT]) -> ModelReply[OutputT]:
        self.calls.append(call)
        if not self._replies:
            raise AssertionError(f"the model was asked once more than prepared, for {call.call_id}")
        reply = self._replies.pop(0)
        if isinstance(reply, ModelFailure):
            raise reply
        if not isinstance(reply, output):
            raise AssertionError(f"{call.call_id} wants a {output.__name__}")
        return ModelReply[OutputT](output=reply, model="scripted", input_tokens=0, output_tokens=0)


def no_text(msg_id: str) -> str | None:
    """The seam for an organizer's text, with nothing behind it."""
    raise AssertionError(f"no organizer text was prepared for {msg_id}")


class World:
    """A real store on a file in the test's own folder."""

    def __init__(self, folder: Path) -> None:
        self.path = folder / "graph.sqlite"
        self.store = SqliteGraphStore(self.path)

    def read_week(
        self, week: ServiceReader, model: ScriptedModel, organizer_text: Callable[[str], str | None] = no_text
    ) -> WeekEvidence:
        return read_week(
            reader=week,
            graph=self.store.task(TASK, EMPLOYEE),
            models=model,
            task_id=TASK,
            employee_id=EMPLOYEE,
            first=MONDAY,
            last=FRIDAY,
            organizer_text=organizer_text,
        )

    def nodes(self, node_type: str) -> list[Row]:
        """(id, props) of every node of that type, whatever its scope."""
        return self._all("SELECT id, props FROM nodes WHERE type=? ORDER BY id", node_type)

    def edges(self, edge_type: str) -> list[Row]:
        """(src, dst, props) of every edge of that type."""
        return self._all("SELECT src, dst, props FROM edges WHERE type=? ORDER BY src, dst", edge_type)

    def everything(self) -> tuple[list[Row], list[Row]]:
        nodes = self._all("SELECT scope, id, type, props, raw FROM nodes ORDER BY scope, id")
        edges = self._all("SELECT scope, src, type, dst, props FROM edges ORDER BY 1, 2, 3, 4, 5")
        return nodes, edges

    def _all(self, sql: str, *bound: str) -> list[Row]:
        connection = sqlite3.connect(self.path)
        try:
            return connection.execute(sql, bound).fetchall()
        finally:
            connection.close()
