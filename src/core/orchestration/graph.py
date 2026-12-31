"""The task graph (ARCHITECTURE.md §4.1): which node runs after which, and nothing about what a node does.

Each node's body is an argument. The graph owns the order and the wrapper around every body.
"""

from collections.abc import Callable, Mapping
from contextlib import ExitStack, suppress
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any, Literal, Protocol

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph

from core.contracts import ContractError, NodeError
from core.orchestration.state import TaskState
from core.ports.model import ModelFailure
from core.ports.service import ServiceFailure
from core.ports.telemetry import Span, Telemetry, Value
from core.telemetry.tracing import Tracing

Update = Mapping[str, object]
Body = Callable[[TaskState], Update]
TaskGraphBuilder = StateGraph[TaskState, None, TaskState, TaskState]
# A clean task takes 11 steps, and each question round three more. No task needs this many.
STEP_LIMIT = 60
WRITE_NODE = "submit"  # the only node whose body reaches the write boundary (§5.1)
# Whatever the time, a task is routed once it has stopped, and it ends with its outcome.
ALWAYS_RUN = frozenset({"route", "verify", "message", "report"})
ErrorKind = Literal["timeout", "dependency_down", "bad_shape", "refused", "bug"]
# What a failed read means for the task. A record that is not there is a mistake of ours, not an outage.
_SERVICE_KINDS: Mapping[str, ErrorKind] = {
    "unavailable": "dependency_down",
    "timeout": "timeout",
    "refused": "refused",
    "bad_shape": "bad_shape",
}


@dataclass(frozen=True, slots=True)
class Bodies:
    """What each node does, in the order of a clean task."""

    frame: Body
    gather: Body
    specialist: Body
    ask: Body
    route: Body
    preflight: Body
    confirm: Body
    submit: Body
    verify: Body
    message: Body
    report: Body


def _never() -> bool:
    return False


def task_graph(
    bodies: Bodies,
    *,
    is_confirmed: Callable[[], bool],
    is_late: Callable[[], bool] = _never,
    telemetry: Telemetry | None = None,
) -> TaskGraphBuilder:
    """The graph of §4.1, not yet compiled.

    `is_confirmed` asks the journal whether the employee's yes to this task's draft is recorded. TaskState
    has no field for it, and the journal is the record of what the employee was told (rule 9).

    `is_late` says whether the task has run out of time (§8.3). It is asked before each node that can still
    be left out. That node then fails as a timeout, so the task goes to `route` and ends.
    """

    def after_confirm(state: TaskState) -> Literal["submit", "route"]:
        try:
            return "submit" if state.error_kind is None and is_confirmed() else "route"
        except Exception:  # an edge is not wrapped, and the framework would save what it raised
            return "route"

    graph: TaskGraphBuilder = StateGraph(TaskState)
    for field in fields(Bodies):
        node = _wrapped(
            field.name, getattr(bodies, field.name), _never if field.name in ALWAYS_RUN else is_late
        )
        graph.add_node(
            field.name,
            _traced(field.name, node, telemetry or Tracing()),
            metadata={"boundary": "write"} if field.name == WRITE_NODE else None,
        )
    graph.add_edge(START, "frame")
    # Every conditional edge names the nodes it can reach (rule 7). A failed node always goes to `route`.
    graph.add_conditional_edges("frame", _after_frame, ["gather", "route"])
    graph.add_conditional_edges("gather", _after_gather, ["specialist", "route"])
    graph.add_conditional_edges("specialist", _after_specialist, ["ask", "route"])
    graph.add_conditional_edges("ask", _after_ask, ["gather", "route"])
    graph.add_conditional_edges("route", _after_route, ["preflight", "verify"])
    graph.add_conditional_edges("preflight", _after_preflight, ["confirm", "route"])
    graph.add_conditional_edges("confirm", after_confirm, ["submit", "route"])
    graph.add_edge(WRITE_NODE, "route")
    graph.add_edge("verify", "message")
    graph.add_edge("message", "report")
    graph.add_edge("report", END)
    return graph


def _after_frame(state: TaskState) -> Literal["gather", "route"]:
    # `frame` writes the reason each time it runs. One that is set says no plug-in works on this (D-30).
    return "route" if state.error_kind is not None or state.reason is not None else "gather"


def _after_gather(state: TaskState) -> Literal["specialist", "route"]:
    return "route" if state.error_kind is not None else "specialist"


def _after_specialist(state: TaskState) -> Literal["ask", "route"]:
    return "ask" if state.error_kind is None and state.need_ids else "route"


def _after_ask(state: TaskState) -> Literal["gather", "route"]:
    """`ask` empties `need_ids` only when every answer is stored. Anything left is a stop."""
    return "route" if state.error_kind is not None or state.need_ids else "gather"


def _after_route(state: TaskState) -> Literal["preflight", "verify"]:
    """A planned write with nothing written yet is the first pass (D-48).

    Every value read here is one `route` wrote in the update this edge follows, so the state before it
    cannot send a second pass to `preflight`. After a stop `route` never gives `confirmed`, and after a
    write that landed it writes `write_status` itself.
    """
    planned = state.error_kind is None and state.reason == "confirmed" and state.write_status is None
    return "preflight" if planned else "verify"


def _after_preflight(state: TaskState) -> Literal["confirm", "route"]:
    return "confirm" if state.error_kind is None and state.sealed_id is not None else "route"


class _Node(Protocol):
    def __call__(self, state: TaskState) -> dict[str, object]: ...


def _wrapped(name: str, body: Body, is_late: Callable[[], bool]) -> _Node:
    def node(state: TaskState) -> dict[str, object]:
        try:
            if is_late():
                return _failed(NodeError(node=name, kind="timeout"))
            update = dict(body(state))
        # Rule 3: the framework saves the text of an exception it is given, so it is given none.
        except Exception as raised:
            return _failed(NodeError(node=name, kind=_kind(raised)))
        # The framework saves an update before it checks it (D-29), so it is checked here first.
        try:
            TaskState.model_validate({**state.model_dump(), **update})
        except ContractError:
            return _failed(NodeError(node=name, kind="bad_shape", field=_unfit_field(state, update)))
        return update

    return node


def _traced(name: str, inner: _Node, telemetry: Telemetry) -> _Node:
    """The node with its span (§7.2). It stands outside `_wrapped`, so a step that failed has its kind.

    A span that cannot be opened or filled never costs the request (D-89). What the node returns or raises
    is passed on as it is.
    """

    def node(state: TaskState) -> dict[str, object]:
        with ExitStack() as opened:
            span = None
            with suppress(Exception):
                span = opened.enter_context(telemetry.span("node", name))
            update = inner(state)
            if span is not None:
                with suppress(Exception):
                    _record(span, name, update)
            return update

    return node


def _record(span: Span, name: str, update: Update) -> None:
    seen: dict[str, Value] = {"assistant.node": name}
    if update.get("error_kind"):
        seen["assistant.error_kind"] = str(update["error_kind"])
    if update.get("changed_from"):
        seen["assistant.route_before"] = str(update["changed_from"])
        seen["assistant.route_after"] = str(update["action"])
        seen["assistant.finding_id"] = str(update["changed_by_finding"])
        span.event("route_changed", {})
    span.set(seen)


def _unfit_field(state: TaskState, update: Mapping[str, object]) -> str | None:
    """The first field of the state the update does not fit. A key that is no field is never repeated."""
    for key in (key for key in update if key in TaskState.model_fields):
        try:
            TaskState.model_validate({**state.model_dump(), key: update[key]})
        except ContractError:
            return key
    return None


def _kind(raised: Exception) -> ErrorKind:
    """Read from the type alone. The message may hold anything, so it is never read."""
    if isinstance(raised, ServiceFailure):
        return _SERVICE_KINDS.get(raised.kind, "bug")
    if isinstance(raised, ModelFailure) and raised.kind == "timeout":
        return "timeout"
    return "bad_shape" if isinstance(raised, ContractError) else "bug"


def _failed(error: NodeError) -> dict[str, object]:
    return {"error_node": error.node, "error_kind": error.kind, "error_field": error.field}


def thread_id(state: TaskState) -> str:
    """One thread per attempt at a task (rule 8)."""
    return f"{state.task_id}:{state.run_attempt}"


def run_to_end(graph: TaskGraphBuilder, checkpoints: Path, start: TaskState) -> TaskState:
    """Runs this attempt's thread to its end. Each checkpoint is on disk before the next node starts (rule 8).

    A thread that was interrupted continues at the node that was interrupted (rule 4). The framework raises
    its own error when a task takes more than STEP_LIMIT steps.
    """
    config: Any = {"configurable": {"thread_id": thread_id(start)}, "recursion_limit": STEP_LIMIT}
    with SqliteSaver.from_conn_string(str(checkpoints)) as saver:
        compiled = graph.compile(checkpointer=saver)
        # `tasks`, not `next`: a kill between a node's result and the checkpoint after it leaves a node that
        # has its result, and none that waits. The framework goes on from that result. A finished thread has
        # no tasks.
        interrupted = bool(compiled.get_state(config).tasks)
        ended = compiled.invoke(None if interrupted else start, config, durability="sync")
    return TaskState.model_validate(ended)
