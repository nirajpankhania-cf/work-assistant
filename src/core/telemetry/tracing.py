"""The trace of each request: `traces/<task_id>.jsonl` in the state folder (ARCHITECTURE.md §7.2, D-67).

One line for each span that has ended, and one when a request starts, so a killed request can be seen. A line
holds IDs, names, numbers and kinds. It never holds what a reader was given or answered, or the text of an
exception. A trace that cannot be written is counted, and the request goes on.
"""

import json
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic
from typing import Any

from core.contracts import Shape
from core.gateway.airlock import Register
from core.gateway.egress import cleaned
from core.ports.model import ModelCall, ModelFailure, ModelPort, ModelReply
from core.ports.telemetry import Span, Telemetry, Value
from core.telemetry.spans import ALLOWED, EventName, SpanKind

FOLDER = "traces"


def trace_file(state_folder: Path, task_id: str) -> Path:
    return state_folder / FOLDER / f"{task_id}.jsonl"


@dataclass(slots=True)
class _Open:
    """A span that has not ended."""

    kind: SpanKind
    attributes: dict[str, Value] = field(default_factory=dict)
    events: list[tuple[EventName, dict[str, Value]]] = field(default_factory=list)
    dropped: int = 0  # attributes that this kind of span may not hold

    def set(self, attributes: Mapping[str, Value]) -> None:
        self.attributes |= self._allowed(attributes)

    def event(self, name: EventName, attributes: Mapping[str, Value]) -> None:
        self.events.append((name, self._allowed(attributes)))

    def _allowed(self, attributes: Mapping[str, Value]) -> dict[str, Value]:
        allowed = {name: value for name, value in attributes.items() if name in ALLOWED[self.kind]}
        self.dropped += len(attributes) - len(allowed)
        return allowed


@dataclass(slots=True)
class _Request:
    """The request that is being worked on. `inside` holds the ID of each open span, innermost last."""

    path: Path
    start: int  # which start of this request it is. One that was killed starts again in the same attempt.
    attempt: int
    register: Register
    spans: int = 0
    inside: list[str] = field(default_factory=list)


class Tracing:
    """The `Telemetry` of one process, which works one request at a time."""

    def __init__(
        self,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        clock: Callable[[], float] = monotonic,
    ) -> None:
        self._now, self._clock = now, clock
        self._request: _Request | None = None
        self.lost = 0  # lines that could not be written

    @contextmanager
    def task(self, state_folder: Path, task_id: str, attempt: int, register: Register) -> Iterator[Span]:
        """`register` holds what may not leave. It is asked when a line is written, so it may still grow."""
        path = trace_file(state_folder, task_id)
        self._request = _Request(path, _starts(path) + 1, attempt, register)
        try:
            with self.span("task", task_id) as span:
                yield span
        finally:
            self._request = None

    @contextmanager
    def span(self, kind: SpanKind, name: str) -> Iterator[Span]:
        span, request = _Open(kind), self._request
        if request is None:  # a read of the run itself, which is no request's
            yield span
            return
        request.spans += 1
        line: dict[str, Any] = {
            "id": f"{request.start}.{request.spans}",
            "parent": request.inside[-1] if request.inside else None,
            "attempt": request.attempt,
            "kind": kind,
            "name": name,
            "started": self._now().isoformat(),
        }
        if kind == "task":
            self._write(request, {**line, "state": "started"}, span)
        request.inside.append(line["id"])
        began, raised = self._clock(), True
        try:
            yield span
            raised = False
        finally:
            request.inside.pop()
            took = round((self._clock() - began) * 1000)
            failed = raised or "assistant.error_kind" in span.attributes
            self._write(request, {**line, "state": "ended", "ms": took, "failed": failed}, span)

    def _write(self, request: _Request, line: dict[str, Any], span: _Open) -> None:
        try:
            line["attributes"] = cleaned(span.attributes, request.register)
            events = [(name, cleaned(attributes, request.register)) for name, attributes in span.events]
            if line["attributes"] != span.attributes or events != span.events:
                events.append(("withheld", {}))
            line["events"] = [{"name": name, "attributes": attributes} for name, attributes in events]
            line["dropped"] = span.dropped
            _append(request.path, json.dumps(line))
        except Exception:  # its text may hold anything, and a trace is never worth a request
            self.lost += 1


def _starts(path: Path) -> int:
    try:
        return path.read_bytes().count(b'"state": "started"')
    except OSError:  # there is no trace yet, or none can be read
        return 0


def _append(path: Path, line: str) -> None:
    path.parent.mkdir(exist_ok=True)
    with path.open("ab+") as file:
        if file.tell():  # a process that was killed may have left half a line
            file.seek(-1, 2)
            line = line if file.read(1) == b"\n" else f"\n{line}"
        file.write(f"{line}\n".encode())


class TracedModels:
    """A ModelPort that leaves one span for each call: which reader, which model and how many tokens. The
    tokens are those of the reply that was used. A failed try before it is in the time and not in them."""

    def __init__(self, models: ModelPort, telemetry: Telemetry) -> None:
        self._models, self._telemetry = models, telemetry

    def ask[OutputT: Shape](self, call: ModelCall, output: type[OutputT]) -> ModelReply[OutputT]:
        with self._telemetry.span("model", call.call_id) as span:
            span.set(
                {
                    "assistant.call_id": call.call_id,
                    "assistant.role": call.role,
                    "assistant.prompt_version": call.prompt_version,
                }
            )
            try:
                reply = self._models.ask(call, output)
            except ModelFailure as failure:
                span.set({"assistant.error_kind": failure.kind})
                raise
            span.set(
                {
                    "llm.model_name": reply.model,
                    "llm.token_count.prompt": reply.input_tokens,
                    "llm.token_count.completion": reply.output_tokens,
                }
            )
            return reply


def note_fallback(telemetry: Telemetry, call_id: str, rung: int) -> None:
    """One rung of the ladder that was used (§8.1). It has no length: it says only that the step was taken."""
    with telemetry.span("fallback", call_id) as span:
        span.set({"assistant.fallback_id": call_id, "assistant.rung": rung})
