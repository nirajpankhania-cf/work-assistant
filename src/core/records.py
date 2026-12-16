"""Records of the company service, after the airlock (ARCHITECTURE.md §1, §5.4).

The rules take these as arguments, so they can be built by hand. A field the service adds later is ignored,
because one new field must not stop a run. The stored raw text still has it, and `unknown_fields` names it so
that the gateway can put an `unknown_field` warning on the trace. A field we rely on is required.
"""

import json
from collections.abc import Mapping
from datetime import date, datetime, time
from typing import Any, ClassVar, Literal, Self, get_args

from pydantic import ConfigDict, Field, model_validator

from core.contracts import AccessLevel, AuthorRole, Id, Minutes, Shape, Text, Usd, require


def raw_text(record: Mapping[str, Any]) -> str:
    """The string the checker accepts as a quote. Take it from the record as received, never from a shape."""
    return json.dumps(record, sort_keys=True, ensure_ascii=False)


class Record(Shape):
    """Read from the service, never sent to it."""

    model_config = ConfigDict(extra="ignore")

    known_unused: ClassVar[frozenset[str]] = frozenset()  # sent by the service today, and needed by nobody


def _record_type(annotation: Any) -> type[Record] | None:
    """The record inside `X`, `X | None` or `tuple[X, ...]`."""
    if isinstance(annotation, type) and issubclass(annotation, Record):
        return annotation
    return next((found for part in get_args(annotation) if (found := _record_type(part))), None)


def unknown_fields(shape: type[Record], record: Mapping[str, Any]) -> tuple[str, ...]:
    """Paths of the fields that neither the shape nor `known_unused` names. Never a value."""
    fields = {str(info.validation_alias or name): info for name, info in shape.model_fields.items()}
    unknown = set(record) - set(fields) - shape.known_unused
    for name in set(record) & set(fields):
        inner = _record_type(fields[name].annotation)
        value = record[name]
        rows = value if isinstance(value, list) else [value]
        if inner is not None:
            nested = [unknown_fields(inner, row) for row in rows if isinstance(row, dict)]
            unknown |= {f"{name}.{path}" for paths in nested for path in paths}
    return tuple(sorted(unknown))


class Task(Record):
    known_unused: ClassVar[frozenset[str]] = frozenset({"channel"})

    task_id: Id
    employee_id: Id
    received_at: datetime
    utterance: Text


class Employee(Record):
    known_unused: ClassVar[frozenset[str]] = frozenset({"title", "grade"})

    employee_id: Id
    name: Text
    email: Text
    home_office: Text
    manager_id: Id | None


class Assignment(Record):
    assignment_id: Id
    employee_id: Id
    project_id: Id
    start: date
    end: date | None


class Site(Record):
    known_unused: ClassVar[frozenset[str]] = frozenset({"address"})

    city: Text


class Client(Record):
    client_id: Id
    name: Text
    email_domain: Text
    site: Site


class Project(Record):
    project_id: Id
    name: Text
    aliases: tuple[str, ...]
    client_id: Id


class Code(Record):
    known_unused: ClassVar[frozenset[str]] = frozenset({"name"})

    code: Id
    project_id: Id | None
    valid_from: date
    valid_to: date | None
    successor: Id | None


class City(Record):
    known_unused: ClassVar[frozenset[str]] = frozenset({"airport"})

    city_id: Id
    city: Text
    tier: int


class CalendarEvent(Record):
    """A private event keeps its ID, day, times and flags only."""

    known_unused: ClassVar[frozenset[str]] = frozenset({"employee_id"})

    event_id: Id
    day: date
    start: time
    end: time
    private: bool
    response: Text
    status: Text
    title: str | None
    location: str | None
    organizer: str | None
    attendees: tuple[str, ...]

    @model_validator(mode="after")
    def _private_event_has_no_detail(self) -> Self:
        detail = self.title or self.location or self.organizer or self.attendees
        require(not (self.private and detail), "a private event with a detail")
        require(self.private or self.title is not None, "an open event without its title")
        return self


class Note(Record):
    known_unused: ClassVar[frozenset[str]] = frozenset({"employee_id"})

    note_id: Id
    day: date
    text: Text


class Message(Record):
    """`author_role` is set by code from the sender. Third-party text stays in the restricted register."""

    known_unused: ClassVar[frozenset[str]] = frozenset({"employee_id", "channel", "from", "to", "subject"})

    msg_id: Id
    sent_at: datetime
    sender: Text
    author_role: AuthorRole
    text: str | None

    @model_validator(mode="after")
    def _third_party_message_has_no_text(self) -> Self:
        require(self.author_role == "employee" or self.text is None, "third-party text past the airlock")
        require(self.author_role != "employee" or self.text is not None, "an employee message without text")
        return self


class PreferenceNote(Record):
    known_unused: ClassVar[frozenset[str]] = frozenset({"employee_id"})

    source_id: Id
    text: Text


class Answer(Record):
    known_unused: ClassVar[frozenset[str]] = frozenset({"task_id"})

    answer_id: Id
    text: Text


class Leg(Record):
    known_unused: ClassVar[frozenset[str]] = frozenset({"airline"})

    depart: time  # local, on the day of the itinerary
    arrive: time


class Lodging(Record):
    known_unused: ClassVar[frozenset[str]] = frozenset({"hotel"})

    nights: int
    nightly_rate_usd: Usd
    taxes_usd: Usd
    refundable: bool


class TravelOption(Record):
    model_config = ConfigDict(validate_by_name=True, validate_by_alias=True)

    known_unused: ClassVar[frozenset[str]] = frozenset({"employee_id", "trip_key", "currency", "quoted_at"})

    option_id: Id
    outbound: Leg
    inbound: Leg = Field(validation_alias="return")  # `return` is a Python keyword
    fare_usd: Usd
    fare_refundable: bool
    lodging: Lodging | None
    ground_usd: Usd


class TravelRequest(Record):
    known_unused: ClassVar[frozenset[str]] = frozenset(
        {"employee_id", "submitted_at", "amended_at", "justification"}
    )

    request_id: Id
    origin_city: str
    destination_city: str
    depart_date: date
    return_date: date
    option_id: str  # empty on some requests made before the assistant
    estimate_usd: Usd
    charge_code: Id
    exception: bool
    state: Text


class SavedEntry(Record):
    """`contracts.Entry` is the strict one that we send."""

    day: date
    code: Id
    minutes: Minutes


class Timesheet(Record):
    known_unused: ClassVar[frozenset[str]] = frozenset({"employee_id", "submitted_at"})

    timesheet_id: Id
    week_start: date
    entries: tuple[SavedEntry, ...]
    state: Text


class OwnerPeriod(Record):
    owner_id: Id
    queue: Text
    effective: date


class Resource(Record):
    known_unused: ClassVar[frozenset[str]] = frozenset({"type", "levels"})

    resource_id: Id
    name: Text
    aliases: tuple[str, ...]
    project_id: Id | None
    owner_history: tuple[OwnerPeriod, ...]


class GroupGrant(Record):
    resource_id: Id
    level: AccessLevel


class Group(Record):
    known_unused: ClassVar[frozenset[str]] = frozenset({"members", "member_groups"})

    group_id: Id
    name: Text
    member_of: tuple[Id, ...]
    grants: tuple[GroupGrant, ...]


class Grant(Record):
    known_unused: ClassVar[frozenset[str]] = frozenset({"employee_id", "granted"})

    grant_id: Id
    resource_id: Id
    level: AccessLevel


class Comment(Record):
    known_unused: ClassVar[frozenset[str]] = frozenset({"at"})

    text: str


class Ticket(Record):
    known_unused: ClassVar[frozenset[str]] = frozenset({"employee_id", "summary", "opened_at"})

    ticket_id: Id
    ticket_type: Literal["access_request", "incident"]
    resource_id: Id
    access_level: AccessLevel
    queue: Text
    state: Text
    updates: tuple[Comment, ...] = ()  # absent until the first comment
