"""The LangGraph state (ARCHITECTURE.md §4.1 rule 2). It is written to disk after every step.

It holds plain values only. LangGraph's checkpointer turns a tuple into a list and warns that it will stop
loading enums and nested models, so there are none here. Every ID has a pattern that ordinary text fails.

LangGraph saves what a node returned BEFORE it checks it against this shape. So the node wrapper must build
TaskState from the old state and the node's update first, and return a NodeError if that is refused.
Question and confirmation counts are not here: a new run attempt starts with clean state, and the journal
is what remembers what the employee was already asked.
"""

from typing import Annotated, Any, Literal

from pydantic import BeforeValidator, Field, StringConstraints

from core.contracts import Action, MissingItem, RouteReason, Shape, Workflow


def _tuple(value: Any) -> Any:
    return tuple(value) if isinstance(value, list) else value


StateId = Annotated[str, StringConstraints(pattern=r"\A[A-Za-z0-9:|_.\-]{1,80}\z")]
FallbackId = Annotated[str, StringConstraints(pattern=r"\A[MX][0-9]{1,2}\z")]


class TaskState(Shape):
    task_id: StateId
    employee_id: StateId
    run_attempt: Annotated[int, Field(ge=1)]  # with the task ID, the thread ID
    workflow: Workflow | None = None
    frame_id: StateId | None = None
    proposal_id: StateId | None = None
    need_ids: Annotated[tuple[StateId, ...], BeforeValidator(_tuple)] = ()  # About.key of each open question
    action: Action | None = None
    reason: RouteReason | None = None
    missing: Annotated[tuple[MissingItem, ...], BeforeValidator(_tuple)] = ()
    changed_from: Action | None = None
    changed_by_finding: StateId | None = None
    sealed_id: StateId | None = None
    write_status: Literal["written", "recovered", "uncertain", "refused"] | None = None
    receipt_ref: StateId | None = None
    brief_hash: StateId | None = None
    fallbacks_used: Annotated[tuple[FallbackId, ...], BeforeValidator(_tuple)] = ()
    error_node: StateId | None = None
    error_kind: Literal["timeout", "dependency_down", "bad_shape", "refused", "bug"] | None = None
    error_field: StateId | None = None
