"""The spans of a finished run, made again from its trace files, for a dashboard (ARCHITECTURE.md §7.2, D-90).

They hold what the file holds and nothing else. The secret scan ran when each line was written.
"""

import hashlib
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Literal, Self

from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import Event, ReadableSpan
from opentelemetry.trace import SpanContext, Status, StatusCode, TraceFlags
from pydantic import AwareDatetime, Field, model_validator

from core.contracts import ContractError, Shape
from core.ports.telemetry import Value
from core.telemetry.spans import ALLOWED, EventName, SpanKind
from core.telemetry.tracing import trace_file

KILLED = "killed: it has no last line"
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
RESOURCE = Resource({"service.name": "assistant", "openinference.project.name": "assistant"})
# The kinds that Phoenix draws (OpenInference).
KINDS: Mapping[SpanKind, str] = {
    "task": "AGENT",
    "node": "CHAIN",
    "http": "TOOL",
    "model": "LLM",
    "guard": "GUARDRAIL",
    "fallback": "CHAIN",
    "decision": "CHAIN",
    "message": "CHAIN",
}

Int = Annotated[int, Field(ge=-(2**63), lt=2**63)]  # what a span can hold. A bigger one is read as a float
Attributes = Mapping[str, str | Int | float | bool | tuple[str, ...]]
SpanId = Annotated[str, Field(pattern=r"^[0-9]+\.[0-9]+$")]  # the start of the request, and the span in it


class _Event(Shape):
    name: EventName
    attributes: Attributes


class _Line(Shape):
    """One line of a trace file, as `Tracing` writes it."""

    id: SpanId
    parent: SpanId | None
    attempt: int
    kind: SpanKind
    name: str
    started: AwareDatetime = Field(ge=EPOCH, lt=datetime(2200, 1, 1, tzinfo=UTC))
    state: Literal["started", "ended"]
    ms: int = Field(default=0, ge=0, lt=10**11)
    failed: bool = False
    attributes: Attributes
    events: tuple[_Event, ...]
    dropped: int

    @model_validator(mode="after")
    def _only_the_request_has_no_parent(self) -> Self:
        is_request = self.kind == "task"
        if is_request != (self.parent is None) or (self.state == "started" and not is_request):
            raise ValueError
        return self


@dataclass(slots=True)
class _Start:
    """One start of a request. A process that was killed left no last line of the request itself."""

    number: str
    begun: _Line | None = None
    ended: dict[str, _Line] = field(default_factory=dict)

    @property
    def request(self) -> _Line | None:
        """The line of the request itself. None: both of them are lost."""
        return next((line for line in self.ended.values() if line.parent is None), self.begun)

    @property
    def is_open(self) -> bool:
        return self.request is not None and self.request.state == "started"


@dataclass(frozen=True, slots=True)
class _Trace:
    task_id: str
    session: str
    request: _Line

    def context(self, line_id: str) -> SpanContext:
        """The IDs come from the start of the request, so a second replay gives the same ones."""
        name = f"{self.task_id} {self.request.id} {self.request.started.isoformat()}"
        return SpanContext(_number(name, 16), _number(f"{name} {line_id}", 8), False, TraceFlags(1))


@dataclass(frozen=True, slots=True)
class Found:
    """What the trace file of one request gives."""

    spans: tuple[ReadableSpan, ...]
    skipped: int = 0  # lines that cannot be read or are there twice
    running: int = 0  # 1 when the request is being worked now. That start is held back
    no_request: int = 0  # starts held back, because both lines of the request itself are lost


def spans_of(state_folder: Path, task_id: str, session: str, *, at_work: bool) -> Found:
    starts, skipped = _starts_in(trace_file(state_folder, task_id))
    running = at_work and bool(starts) and starts[-1].is_open
    if running:
        starts.pop()
    spans = [span for start in starts for span in _spans(start, task_id, session)]
    return Found(tuple(spans), skipped, int(running), sum(start.request is None for start in starts))


def _spans(start: _Start, task_id: str, session: str) -> Iterator[ReadableSpan]:
    if (request := start.request) is None:
        return
    trace = _Trace(task_id, session, request)
    for line in start.ended.values():
        lost = line.parent is not None and line.parent not in start.ended
        status = Status(StatusCode.OK)
        if line.failed:
            status = Status(StatusCode.ERROR, str(line.attributes.get("assistant.error_kind", "failed")))
        yield _span(trace, line, request.id if lost else line.parent, _end(line), status)
    if start.is_open:
        last = max([request.started, *map(_end, start.ended.values())])
        yield _span(trace, request, None, last, Status(StatusCode.ERROR, KILLED))


def _starts_in(path: Path) -> tuple[list[_Start], int]:
    """Each start of the request, in order, and how many lines cannot be read or are there twice."""
    starts: list[_Start] = []
    seen: set[tuple[str, datetime, str]] = set()
    skipped = 0
    for raw in path.read_bytes().splitlines():
        try:
            line = _Line.model_validate_json(raw)
        except ContractError:
            skipped += 1
            continue
        if (key := (line.id, line.started, line.state)) in seen:
            skipped += 1
            continue
        seen.add(key)
        number = line.id.split(".")[0]
        start = next((start for start in reversed(starts) if start.number == number), None)
        if start is None or line.state == "started":
            start = _Start(number)
            starts.append(start)
        if line.state == "started":
            start.begun = line
        elif line.id in start.ended:
            skipped += 1
        else:
            start.ended[line.id] = line
    return starts, skipped


def _number(text: str, size: int) -> int:
    return int.from_bytes(hashlib.sha256(text.encode()).digest()[:size])


def _nanoseconds(at: datetime) -> int:
    return (at - EPOCH) // timedelta(microseconds=1) * 1000


def _end(line: _Line) -> datetime:
    return line.started + timedelta(milliseconds=line.ms)


def _span(trace: _Trace, line: _Line, parent: str | None, end: datetime, status: Status) -> ReadableSpan:
    def allowed(attributes: Attributes) -> dict[str, Value]:
        return {name: value for name, value in attributes.items() if name in ALLOWED[line.kind]}

    return ReadableSpan(
        name=line.name,
        context=trace.context(line.id),
        parent=trace.context(parent) if parent else None,
        resource=RESOURCE,
        attributes={
            **allowed(line.attributes),
            "openinference.span.kind": KINDS[line.kind],
            "session.id": trace.session,
            "assistant.task_id": trace.task_id,
        },
        # The file does not say when in the span an event happened.
        events=[Event(event.name, allowed(event.attributes), _nanoseconds(end)) for event in line.events],
        status=status,
        start_time=_nanoseconds(line.started),
        end_time=_nanoseconds(end),
    )
