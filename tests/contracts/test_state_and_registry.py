"""TaskState across a real LangGraph stop and resume, and what a plug-in must not declare."""

import dataclasses
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph

from core import contracts as c
from core.orchestration.registry import ActionRow, SpecialistInput, SpecRefused, WorkflowSpec, load_specs
from core.orchestration.state import TaskState

STATE = TaskState(
    task_id="T-1",
    employee_id="E-1",
    run_attempt=1,
    workflow="it",
    need_ids=("event:EV-1", "task:T-1"),
    action="clarify",
    reason="dependency_down",
    missing=("charge_code",),
    fallbacks_used=("M3", "X2"),
    error_node="gather",
    error_kind="timeout",
)


# ---------- state ----------
def _graph(seen: list[TaskState]) -> Any:
    def record(state: TaskState) -> dict[str, Any]:
        seen.append(state)
        return {}

    builder = StateGraph(TaskState)
    builder.add_node("first", lambda _: {"frame_id": "F-1"})
    builder.add_node("second", record)
    builder.add_edge(START, "first")
    builder.add_edge("first", "second")
    builder.add_edge("second", END)
    return builder


def test_state_resumed_from_a_closed_checkpoint_file_is_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("LANGGRAPH_STRICT_MSGPACK", "true")
    path, thread = str(tmp_path / "checkpoints.sqlite"), {"configurable": {"thread_id": "T-1:1"}}
    seen: list[TaskState] = []
    with SqliteSaver.from_conn_string(path) as saver:
        stopped = _graph(seen).compile(checkpointer=saver, interrupt_before=["second"])
        stopped.invoke(STATE, thread, durability="sync")

    with SqliteSaver.from_conn_string(path) as saver:
        _graph(seen).compile(checkpointer=saver).invoke(None, thread, durability="sync")

    assert (seen, caplog.messages) == ([STATE.model_copy(update={"frame_id": "F-1"})], [])


@pytest.mark.parametrize("value", ["Dr Smith visit", "two\nlines", "", "x" * 81], ids=repr)
def test_text_in_an_id_field_of_the_state_is_refused(value: str) -> None:
    with pytest.raises(c.ContractError):
        TaskState(task_id="T-1", employee_id="E-1", run_attempt=1, frame_id=value)


# ---------- registry ----------
def _no_proposal(_: SpecialistInput) -> c.Proposal[c.ITFacts, c.ITDraft]:
    raise NotImplementedError


def _no_brief(*_: Any) -> c.MessageBrief:
    raise NotImplementedError


SPEC = WorkflowSpec[c.ITFacts, c.ITDraft](
    name="it",
    intent_schema=c.ITIntent,
    facts_schema=c.ITFacts,
    draft_schema=c.ITDraft,
    material_fields=frozenset(c.ITDraft.model_fields),
    evidence_plan=(),
    get_allowlist=frozenset({"/v1/resources"}),
    specialist=_no_proposal,
    write_kinds=frozenset({"ticket_create", "ticket_comment"}),
    action_rows=(
        ActionRow(
            when=lambda _: True, action="submit", reason="confirmed", states=("pending_owner_approval",)
        ),
    ),
    decline_map={},
    brief_builder=_no_brief,
    message_templates={("submit", "pending_owner_approval"): "template"},
    required_evidence=(),
)


def test_sound_spec_is_registered_under_its_name() -> None:
    assert load_specs([SPEC]) == {"it": SPEC}


def _bad_specs() -> dict[str, Callable[[], list[Any]]]:
    change = dataclasses.replace
    row = SPEC.action_rows[0]
    bad_action: Any = "approve"
    return {
        "a POST route": lambda: [change(SPEC, get_allowlist=frozenset({"/v1/confirmations"}))],
        "material outside the draft": lambda: [change(SPEC, material_fields=frozenset({"summary"}))],
        "a state with no template": lambda: [change(SPEC, message_templates={})],
        "an action outside the five": lambda: [
            change(
                SPEC,
                action_rows=(change(row, action=bad_action),),
                message_templates={(bad_action, "pending_owner_approval"): "template"},
            )
        ],
        "one workflow twice": lambda: [SPEC, SPEC],
    }


@pytest.mark.parametrize("build", _bad_specs().values(), ids=_bad_specs().keys())
def test_unsafe_spec_at_load_is_refused(build: Callable[[], list[Any]]) -> None:
    with pytest.raises(SpecRefused):
        load_specs(build())
