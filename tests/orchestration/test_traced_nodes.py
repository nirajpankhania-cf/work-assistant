"""Each step of a request leaves one span (§7.2, D-67)."""

import json
from pathlib import Path
from typing import Any

from core.gateway.airlock import Register
from core.orchestration.graph import Bodies, run_to_end, task_graph
from core.orchestration.state import TaskState
from core.ports.service import ServiceFailure
from core.telemetry.tracing import Tracing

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
