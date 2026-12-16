"""The records that cross an agent boundary (ARCHITECTURE.md §2.2).

Frozen: a change needs both people to agree.

Every shape is immutable and strict, and refuses unknown fields. A refusal raises ContractError, which names
the shape, the field and the rule and never holds the rejected input.

A reader model may not be given these shapes as an output schema. The deployed readers refuse `oneOf` and
number ranges, and a model must not set a source ID. Reader schemas are flat and live in core/llm/schemas.py.
"""

from datetime import date, datetime, time, timedelta
from typing import Annotated, Any, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    TypeAdapter,
    ValidationError,
    model_validator,
)

# Private to pydantic, which exports no public name for it. The tests for refusals fail if it moves.
from pydantic._internal._model_construction import ModelMetaclass

# ---------- the base ----------


class ContractError(Exception):
    """A value that does not fit its shape. Not a ValueError: pydantic would wrap it with the input."""


def _refusal(shape: Any, error: ValidationError) -> ContractError:
    # An unknown key or tag can itself be private text, so only this shape's own field names are repeated.
    fields = getattr(shape, "model_fields", {})
    found = error.errors(include_input=False, include_url=False, include_context=False)
    rules = [f"{next((p for p in e['loc'] if p in fields), '(whole)')}: {e['type']}" for e in found]
    return ContractError(f"{getattr(shape, '__name__', 'record')} refused: {', '.join(rules)}")


class _SafeConstruction(ModelMetaclass):
    """Replaces the error of `SomeShape(...)`. An `__init__` or a wrap validator would also do it,
    but pydantic then validates nested JSON as Python values, and strict mode refuses every date and list."""

    def __call__(cls, *args: Any, **values: Any) -> Any:
        try:
            return super().__call__(*args, **values)
        except ValidationError as error:
            refusal = _refusal(cls, error)
        # Raised outside the except block, so the original error is not attached as context.
        raise refusal


class Shape(BaseModel, metaclass=_SafeConstruction):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid", hide_input_in_errors=True)

    @classmethod
    def model_validate(cls, obj: Any, **options: Any) -> Self:
        try:
            return super().model_validate(obj, **options)
        except ValidationError as error:
            refusal = _refusal(cls, error)
        raise refusal

    @classmethod
    def model_validate_json(cls, json_data: str | bytes | bytearray, **options: Any) -> Self:
        try:
            return super().model_validate_json(json_data, **options)
        except ValidationError as error:
            refusal = _refusal(cls, error)
        raise refusal


def load[T](adapter: TypeAdapter[T], text: str | bytes) -> T:
    """Read one of several shapes from JSON, for example load(DRAFT, text)."""
    try:
        return adapter.validate_json(text)
    except ValidationError as error:
        refusal = _refusal(None, error)
    raise refusal


def require(rule: bool, message: str) -> None:
    """Every rule in a shape goes through here. A ValueError would leave with the rejected input attached."""
    if not rule:
        raise ContractError(message)


def _monday(day: date) -> date:
    require(day.weekday() == 0, "not a Monday")
    return day


# ---------- shared words ----------

Id = Annotated[str, StringConstraints(min_length=1)]
Text = Annotated[str, StringConstraints(min_length=1)]
Minutes = Annotated[int, Field(gt=0)]
Usd = Annotated[int, Field(ge=0)]
Count = Annotated[int, Field(ge=0)]
Sha256 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
Monday = Annotated[date, AfterValidator(_monday)]

Workflow = Literal["timesheet", "travel", "it"]
Action = Literal["submit", "amend", "update_existing", "clarify", "no_action"]
MissingItem = Literal["unallocated_time", "charge_code"]
AccessLevel = Literal["read", "edit"]
History = Literal["worked_before", "never_had", "never_tried", "unknown"]
WorkCategory = Literal["project", "admin", "training", "travel", "not_work"]
AuthorRole = Literal["employee", "third_party"]
Agent = Literal[
    "router", "evidence", "timesheet", "travel", "access", "liaison", "submitter", "messenger", "reporter"
]

# ---------- the request ----------


class TimesheetIntent(Shape):
    workflow: Literal["timesheet"] = "timesheet"
    week_start: Monday | None  # None: the request names no week


class TravelIntent(Shape):
    workflow: Literal["travel"] = "travel"
    kind: Literal["new", "change"]
    client_mention: Text | None = None
    city_mention: Text | None = None
    request_ref_mention: Text | None = None


class ITIntent(Shape):
    workflow: Literal["it"] = "it"
    resource_mention: Text | None
    level: Literal["read", "edit", "unknown"]
    history: History


class RequestFrame(Shape):
    """What was asked. Holds the employee's words, so it lives in the graph store and never in TaskState."""

    task_id: Id
    employee_id: Id  # from the queue record, never from a model
    received_at: datetime
    as_of: date
    intent: Annotated[TimesheetIntent | TravelIntent | ITIntent, Field(discriminator="workflow")]
    # Set when the pilot does not cover the request. `intent` then holds the nearest workflow.
    unsupported: Literal["out_of_scope", "for_someone_else", "undo", "unclear"] | None = None


# ---------- what the readers found ----------


class Span(Shape):
    source_id: Id
    quote: Text  # an exact substring of the source


class WorkClaim(Shape):
    day: date
    minutes: Minutes
    category: WorkCategory
    project_mention: Text | None = None
    destination_mention: Text | None = None
    span: Span


class EventFact(Shape):
    """All that a third-party message can produce."""

    msg_id: Id
    kind: Literal["cancellation", "none"]
    event_index: Count | None  # a position in the candidate list

    @model_validator(mode="after")
    def _index_goes_with_a_cancellation(self) -> Self:
        require((self.kind == "cancellation") == (self.event_index is not None), "index and kind disagree")
        return self


class About(Shape):
    type: Literal["event", "task"]
    id: Id

    @property
    def key(self) -> str:
        """The service's and the journal's name for this subject."""
        return f"{self.type}:{self.id}"


class AnswerFact(Shape):
    """One fact from an answer. An answer that states two pieces of work gives two facts."""

    about: About
    disposition: Literal[
        "work", "same_session", "no_work", "names_choice", "states_history", "undecided", "generic"
    ]
    minutes: Minutes | None = None
    category: WorkCategory | None = None
    project_mention: Text | None = None
    choice_index: Count | None = None
    history: History | None = None
    span: Span

    @model_validator(mode="after")
    def _only_the_fields_of_its_disposition(self) -> Self:
        work = self.disposition == "work"
        require(work == (self.minutes is not None) == (self.category is not None), "minutes and category")
        require(work or self.project_mention is None, "project_mention")
        require((self.disposition == "names_choice") == (self.choice_index is not None), "choice_index")
        require((self.disposition == "states_history") == (self.history is not None), "history")
        return self


class HistoryClaim(Shape):
    history: History
    span: Span


class PreferenceConstraint(Shape):
    kind: Literal["earliest_departure", "latest_arrival", "other"]
    time: time | None
    span: Span

    @model_validator(mode="after")
    def _a_time_limit_has_a_time(self) -> Self:
        require((self.kind == "other") == (self.time is None), "time")
        return self


class Preferences(Shape):
    source_id: Id
    prefer_refundable: bool
    constraints: tuple[PreferenceConstraint, ...] = ()


class PolicyParams(Shape):
    """The numbers read from the policies in force (M8). The rules take them as an argument."""

    limit_usd_by_tier: tuple[tuple[int, Usd], ...]
    same_day_departure_from: time  # an event that starts earlier needs travel the day before
    same_day_return_until: time  # an event that ends later needs a return the day after
    arrival_buffer_minutes: Count
    departure_buffer_minutes: Count
    service_desk_queue: Text


# ---------- what a specialist proposes ----------


class Entry(Shape):
    day: date
    code: Id
    minutes: Minutes


def _one_entry_per_day_and_code(entries: tuple[Entry, ...]) -> tuple[Entry, ...]:
    require(len({(e.day, e.code) for e in entries}) == len(entries), "two entries for one day and code")
    return tuple(sorted(entries, key=lambda e: (e.day, e.code)))


Entries = Annotated[tuple[Entry, ...], AfterValidator(_one_entry_per_day_and_code)]


class TimesheetFacts(Shape):
    week_start: Monday | None
    entries: Entries
    confirmed_minutes: Count
    open_items: tuple[Id, ...]

    @model_validator(mode="after")
    def _total_is_the_sum(self) -> Self:
        require(self.confirmed_minutes == sum(e.minutes for e in self.entries), "total is not the sum")
        return self


class TravelFacts(Shape):
    """None or an empty string means the point could not be settled."""

    request_ref: str
    depart_date: date | None
    return_date: date | None
    option_id: str
    estimate_usd: Usd | None
    exception_required: bool
    charge_code: str


class ITFacts(Shape):
    resource_id: str
    access_level: AccessLevel | None
    ticket_type: Literal["access_request", "incident", "none"]
    queue: str
    existing_ticket: str


class TimesheetDraft(Shape):
    workflow: Literal["timesheet"] = "timesheet"
    employee_id: Id
    week_start: Monday
    entries: Entries

    @model_validator(mode="after")
    def _entries_are_in_the_week(self) -> Self:
        last = self.week_start + timedelta(days=6)
        require(all(self.week_start <= e.day <= last for e in self.entries), "entry outside the week")
        return self


class TravelDraft(Shape):
    workflow: Literal["travel"] = "travel"
    employee_id: Id
    request_id: str  # empty for a new trip
    option_id: Id
    estimate_usd: Usd
    charge_code: Id
    exception: bool


class ITDraft(Shape):
    workflow: Literal["it"] = "it"
    employee_id: Id
    ticket_type: Literal["access_request", "incident"]
    resource_id: Id
    access_level: AccessLevel
    queue: Id
    existing_ticket: str  # empty for a new ticket


# The draft is the material: the same fields the service reduces a draft to before it hashes.
Draft = Annotated[TimesheetDraft | TravelDraft | ITDraft, Field(discriminator="workflow")]
DRAFT: TypeAdapter[TimesheetDraft | TravelDraft | ITDraft] = TypeAdapter(Draft)


class TimesheetExtras(Shape):
    kind: Literal["timesheet_create"] = "timesheet_create"


class TripExtras(Shape):
    kind: Literal["travel_create"] = "travel_create"
    origin_city: Text
    destination_city: Text
    depart_date: date
    return_date: date
    justification: Text  # from a template


class AmendmentExtras(Shape):
    kind: Literal["travel_amend"] = "travel_amend"
    justification: Text  # from a template


class TicketExtras(Shape):
    kind: Literal["ticket_create"] = "ticket_create"
    summary: Text  # from a template


class CommentExtras(Shape):
    kind: Literal["ticket_comment"] = "ticket_comment"
    text: Text  # from a template. Names the task, so a lost comment can be found.


WriteKind = Literal["timesheet_create", "travel_create", "travel_amend", "ticket_create", "ticket_comment"]
WriteExtras = Annotated[
    TimesheetExtras | TripExtras | AmendmentExtras | TicketExtras | CommentExtras, Field(discriminator="kind")
]


def _write_kind(draft: Shape) -> WriteKind:
    match draft:
        case TimesheetDraft():
            return "timesheet_create"
        case TravelDraft():
            return "travel_amend" if draft.request_id else "travel_create"
        case ITDraft():
            return "ticket_comment" if draft.existing_ticket else "ticket_create"
        case _:
            raise ContractError("not a draft")


class QuestionNeed(Shape):
    about: About
    reason: Literal[
        "hold", "uncovered_event", "unclear_work", "charge_code", "history_unknown", "which_record"
    ]
    field: MissingItem | None  # what stays missing if the answer does not settle it
    template_vars: tuple[tuple[Text, Text], ...] = ()  # IDs, dates and times. Never a title.


class Finding(Shape):
    finding_id: Id
    agent: Agent
    kind: Literal[
        "holds_access",
        "open_ticket",
        "pending_trip_request",
        "existing_timesheet",
        "uncovered_event",
        "code_unresolved",
        "resource_unresolved",
        "no_business_event",
        "no_suitable_option",
    ]
    subject_id: Id
    support: tuple[Id, ...]


class Support(Shape):
    source_id: Id
    quote: Text | None  # None: the whole record is the quote


class Decision(Shape):
    """One decisive point and the sources it rests on. Q7 turns these into citations."""

    decision_id: Id
    rule: Id
    claim: Text
    supported_by: Annotated[tuple[Support, ...], Field(min_length=1)]


class Proposal[FactsT: Shape, DraftT: Shape](Shape):
    """A specialist's result, for example Proposal[TravelFacts, TravelDraft]. Stored as a graph node."""

    facts: FactsT
    draft: DraftT | None = None
    write_extras: WriteExtras | None = None
    needs: tuple[QuestionNeed, ...] = ()
    blockers: tuple[MissingItem, ...] = ()
    findings: tuple[Finding, ...] = ()
    decisions: tuple[Id, ...] = ()

    @model_validator(mode="after")
    def _a_draft_is_complete(self) -> Self:
        require((self.draft is None) == (self.write_extras is None), "draft and write_extras go together")
        if self.draft is not None and self.write_extras is not None:
            require(not self.needs and not self.blockers, "a draft with something still open")
            require(self.write_extras.kind == _write_kind(self.draft), "write_extras of another kind")
        return self


# ---------- the route ----------

RouteReason = Literal[
    # submit, amend, update_existing
    "confirmed",
    # no_action
    "already_held",
    "already_recorded",
    "withheld",
    "unsupported",
    # clarify
    "blocked",
    "history_unsettled",
    "record_unresolved",
    "not_ready",
    "declined",
    "hash_mismatch",  # the employee said yes, and nothing was written
    "budget_spent",
    "dependency_down",
    "time_limit",
    "internal_failure",
    "write_uncertain",
    "writes_disabled",
]
_NO_ACTION: frozenset[RouteReason] = frozenset(
    {"already_held", "already_recorded", "withheld", "unsupported"}
)


class RouteDecision(Shape):
    action: Action
    reason: RouteReason
    missing: tuple[MissingItem, ...] = ()
    changed_from: Action | None = None
    changed_by_finding: Id | None = None

    @model_validator(mode="after")
    def _the_reason_explains_the_action(self) -> Self:
        if self.reason == "confirmed":
            require(self.action in ("submit", "amend", "update_existing"), "action and reason disagree")
        elif self.reason in _NO_ACTION:
            require(self.action == "no_action", "action and reason disagree")
        else:
            require(self.action == "clarify", "action and reason disagree")
        require((self.reason == "blocked") == bool(self.missing), "only a blocked route misses an item")
        require((self.changed_from is None) == (self.changed_by_finding is None), "a change needs a finding")
        return self


# ---------- confirm and write ----------


class SealedDraft(Shape):
    """A journal row, written once by the pre-confirmation checks."""

    sealed_id: Id
    task_id: Id
    draft_attempt: Annotated[int, Field(ge=1)]
    material: Draft
    write_extras: WriteExtras
    material_hash: Sha256

    @model_validator(mode="after")
    def _extras_fit_the_draft(self) -> Self:
        require(self.write_extras.kind == _write_kind(self.material), "write_extras of another kind")
        return self


class Confirmation(Shape):
    sealed_id: Id
    confirmation_id: Id
    service_hash: Sha256


class HashMismatch(Shape):
    """The employee confirmed, and the service hashed something else. Kept in the journal. The task writes
    nothing, now or with a later draft."""

    sealed_id: Id
    confirmation_id: Id
    sealed_hash: Sha256
    service_hash: Sha256

    @model_validator(mode="after")
    def _the_hashes_differ(self) -> Self:
        require(self.sealed_hash != self.service_hash, "equal hashes are a confirmation")
        return self


DraftField = Literal[
    "week_start",
    "entries",
    "request_id",
    "option_id",
    "estimate_usd",
    "charge_code",
    "exception",
    "ticket_type",
    "resource_id",
    "access_level",
    "queue",
    "existing_ticket",
]


class Declined(Shape):
    """How a decline was read. The employee's comment is free text and is not kept."""

    sealed_id: Id
    reading: Literal["field_wrong", "withholds", "not_ready", "private_detail", "unknown"]
    fields: tuple[DraftField, ...] = ()

    @model_validator(mode="after")
    def _a_wrong_field_is_named(self) -> Self:
        require((self.reading == "field_wrong") == bool(self.fields), "fields")
        return self


class WriteResult(Shape):
    """`recovered`: the acknowledgment was lost and a lookup found the record.
    `uncertain`: it was lost and no lookup found one. Nothing is sent again."""

    status: Literal["written", "recovered", "uncertain", "refused"]
    record_id: Id | None = None
    state: Text | None = None

    @model_validator(mode="after")
    def _a_receipt_goes_with_a_write(self) -> Self:
        landed = self.status in ("written", "recovered")
        require(landed == (self.record_id is not None) == (self.state is not None), "receipt")
        return self


# ---------- the message and the outcome ----------


class FactPhrase(Shape):
    slot: Annotated[str, StringConstraints(pattern=r"^[a-z_]+$")]
    phrase: Text  # written by code. Carries the value and its role: "leaving on 3 August".


class MessageBrief(Shape):
    """The writer's only input. No slot holds the words of a note, message, answer, request or title."""

    workflow: Workflow
    action: Action
    workflow_state: Text
    slots: tuple[FactPhrase, ...]
    required_slots: tuple[str, ...]

    @model_validator(mode="after")
    def _required_slots_exist_once(self) -> Self:
        names = [s.slot for s in self.slots]
        require(len(set(names)) == len(names), "a slot twice")
        require(set(self.required_slots) <= set(names), "a required slot is absent")
        return self


class EmployeeMessage(Shape):
    text: Annotated[str, StringConstraints(min_length=120, max_length=900)]
    source: Literal["model", "template"]
    writer_model: Text | None = None
    attempts: Count
    failed_checks: tuple[Literal["C1", "C2", "C3", "C4", "C5", "C6", "C7"], ...] = ()

    @model_validator(mode="after")
    def _a_model_message_names_its_model(self) -> Self:
        require((self.source == "model") == (self.writer_model is not None), "writer_model")
        return self


class Citation(Shape):
    claim: Text
    source_id: Id
    quote: Annotated[str, StringConstraints(min_length=15)]


class FollowUp(Shape):
    field: MissingItem
    question: Annotated[str, StringConstraints(min_length=15)]


class _Outcome(Shape):
    task_id: Id
    action: Action
    policy_ids: tuple[Id, ...]
    missing_information: tuple[MissingItem, ...]
    follow_up_questions: tuple[FollowUp, ...]
    receipt_ref: str
    workflow_state: Text  # whatever the system of record shows, so not a closed list
    citations: tuple[Citation, ...]
    employee_message: Annotated[str, StringConstraints(min_length=120)]

    @model_validator(mode="after")
    def _missing_items_are_asked_about(self) -> Self:
        require(not self.missing_information or self.action == "clarify", "missing item without a clarify")
        asked = sorted(f.field for f in self.follow_up_questions)
        require(asked == sorted(self.missing_information), "one question per missing item")
        return self


class TimesheetOutcome(_Outcome):
    workflow: Literal["timesheet"] = "timesheet"
    action: Literal["submit", "clarify", "no_action"]
    missing_information: tuple[Literal["unallocated_time"], ...] = ()
    facts: TimesheetFacts


class TravelOutcome(_Outcome):
    workflow: Literal["travel"] = "travel"
    action: Literal["submit", "amend", "clarify", "no_action"]
    missing_information: tuple[Literal["charge_code"], ...] = ()
    facts: TravelFacts


class ITOutcome(_Outcome):
    workflow: Literal["it"] = "it"
    action: Literal["submit", "update_existing", "clarify", "no_action"]
    missing_information: tuple[()] = ()
    facts: ITFacts


Outcome = Annotated[TimesheetOutcome | TravelOutcome | ITOutcome, Field(discriminator="workflow")]
OUTCOME: TypeAdapter[TimesheetOutcome | TravelOutcome | ITOutcome] = TypeAdapter(Outcome)


class NodeError(Shape):
    """Why a node failed. Never an exception message."""

    node: Id
    kind: Literal["timeout", "dependency_down", "bad_shape", "refused", "bug"]
    field: Id | None = None
