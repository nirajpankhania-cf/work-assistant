"""Each step of a request leaves one span (§7.2, D-67)."""

import json
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from core.gateway.airlock import Register
from core.orchestration.graph import Bodies, run_to_end, task_graph
from core.orchestration.state import TaskState
from core.ports.service import ServiceFailure
from core.ports.telemetry import Span, Telemetry, Value
from core.run.alarm import TimeUp
from core.telemetry.spans import EventName, SpanKind
from core.telemetry.tracing import Tracing
from tests.orchestration.graphs import Script, run

TASK = "T-1"
START = TaskState(task_id=TASK, employee_id="E-1", run_attempt=1)


def _nothing(_state: TaskState) -> dict[str, object]:
    return {}


def _steps(folder: Path, **changed: Any) -> list[dict[str, Any]]:
    """The node spans of one task, whose bodies do nothing but what `changed` says."""
    tracing = Tracing()
    route = {"action": "no_action", "reason": "already_held"}
    given = {**dict.fromkeys(Bodies.__dataclass_fields__, _nothing), "route": lambda _: route, **changed}
    graph = task_graph(Bodies(**given), is_confirmed=lambda: False, telemetry=tracing)
    with tracing.task(folder, TASK, 1, Register()):
        run_to_end(graph, folder / "checkpoints.sqlite", START)
    return _left(folder)


def _left(folder: Path) -> list[dict[str, Any]]:
    lines = (folder / "traces" / f"{TASK}.jsonl").read_text("utf-8").splitlines()
    return [line for line in map(json.loads, lines) if line["kind"] == "node"]


def test_each_step_leaves_a_span_in_the_order_they_ran(tmp_path: Path) -> None:
    assert [step["name"] for step in _steps(tmp_path)] == [
        "frame",
        "gather",
        "specialist",
        "route",
        "verify",
        "message",
        "report",
    ]


def test_step_that_failed_leaves_the_kind_and_not_the_text(tmp_path: Path) -> None:
    def broken(_state: TaskState) -> dict[str, object]:
        raise ServiceFailure("unavailable") from ValueError("Heron42lake")

    [gather] = [step for step in _steps(tmp_path, gather=broken) if step["name"] == "gather"]

    assert (gather["failed"], gather["attributes"]) == (
        True,
        {"assistant.node": "gather", "assistant.error_kind": "dependency_down"},
    )


def test_route_that_a_finding_changed_leaves_both_routes(tmp_path: Path) -> None:
    changed = {
        "action": "no_action",
        "reason": "already_held",
        "changed_from": "submit",
        "changed_by_finding": "F-1",
    }

    [route] = [step for step in _steps(tmp_path, route=lambda _: changed) if step["name"] == "route"]

    assert (route["events"], route["attributes"]) == (
        [{"name": "route_changed", "attributes": {}}],
        {
            "assistant.node": "route",
            "assistant.route_before": "submit",
            "assistant.route_after": "no_action",
            "assistant.finding_id": "F-1",
        },
    )


# ---------- a record for the trace never costs the request ----------
CHANGED = {"action": "amend", "reason": "confirmed", "changed_from": "submit", "changed_by_finding": "F-1"}


class _Broken(Exception):
    """What the telemetry raises here. No node raises it."""


class _BrokenSpan:
    def __init__(self, broken: str) -> None:
        self._broken = broken

    def set(self, attributes: Mapping[str, Value]) -> None:
        if self._broken == "set":
            raise _Broken

    def event(self, name: EventName, attributes: Mapping[str, Value]) -> None:
        if self._broken == "event":
            raise _Broken


class _BrokenTelemetry:
    """Raises at one step: `open` a span, `set` its attributes or add an `event`."""

    def __init__(self, broken: str) -> None:
        self._broken = broken

    @contextmanager
    def span(self, kind: SpanKind, name: str) -> Iterator[Span]:
        if self._broken == "open":
            raise _Broken
        yield _BrokenSpan(self._broken)


@pytest.mark.parametrize("broken", ["set", "event", "open"])
def test_request_whose_trace_cannot_be_recorded_ends_as_with_one_that_can(
    tmp_path: Path, broken: str
) -> None:
    replies = {"route": [CHANGED, {**CHANGED, "write_status": "written", "receipt_ref": "R-1"}]}
    recorded = run(Script(**replies), tmp_path / "recorded.sqlite")

    ended = run(Script(**replies), tmp_path / "broken.sqlite", telemetry=_BrokenTelemetry(broken))

    assert (ended, ended.action) == (recorded, "amend")


@pytest.mark.parametrize("broken", ["set", "event", "open"])
def test_node_that_failed_ends_with_its_own_kind_when_the_trace_cannot_be_recorded(
    tmp_path: Path, broken: str
) -> None:
    # The route is changed too, because only that step adds an event.
    script = Script(gather=[ServiceFailure("unavailable")], route=[{**CHANGED, "action": "clarify"}])

    ended = run(script, tmp_path / "c.sqlite", confirmed=False, telemetry=_BrokenTelemetry(broken))

    assert (ended.error_node, ended.error_kind, ended.action) == ("gather", "dependency_down", "clarify")


class _Killed(BaseException):
    """Ends a run as a killed process does: the wrapper around a node does not catch it."""


@pytest.mark.parametrize(
    "telemetry",
    [Tracing(), _BrokenTelemetry("set"), _BrokenTelemetry("open")],
    ids=["working", "set", "open"],
)
def test_exception_that_leaves_a_node_is_passed_on(tmp_path: Path, telemetry: Telemetry) -> None:
    with pytest.raises(_Killed):
        run(Script(gather=[_Killed()]), tmp_path / "c.sqlite", telemetry=telemetry)


def test_node_that_ran_out_of_time_leaves_a_line_that_says_it_failed(tmp_path: Path) -> None:
    def out_of_time(_state: TaskState) -> dict[str, object]:
        raise TimeUp

    with pytest.raises(TimeUp):
        _steps(tmp_path, gather=out_of_time)

    assert [(step["name"], step["failed"]) for step in _left(tmp_path)] == [
        ("frame", False),
        ("gather", True),
    ]
