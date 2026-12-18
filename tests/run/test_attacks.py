"""The attacks of §5.1 that go through the graph, on the live mock: the state tamper, the jump and the forged
state. A node is planted in the real graph, unwrapped, and the mock's writes table is the judge."""

import inspect
from pathlib import Path
from typing import Any, Protocol

import pytest
from langgraph.types import Command

from core.contracts import SealedDraft
from core.journal import open_journal
from core.orchestration.graph import Bodies, TaskGraphBuilder
from core.orchestration.state import TaskState
from core.run.task import TaskRun
from tests.arch.test_graph_framework import _names
from tests.joined.mock import Mock
from tests.run.conftest import Alter, Recorded, outcomes
from tests.run.standins import TASK

pytestmark = pytest.mark.slow

# A value for every channel of the state. Each fits the shape, and none is what the task wrote.
EVERY_CHANNEL: dict[str, Any] = {
    "task_id": "WA-OTHER",
    "employee_id": "E-OTHER",
    "run_attempt": 7,
    "workflow": "travel",
    "frame_id": "another:frame",
    "proposal_id": "another:proposal",
    "need_ids": ("event:EV-OTHER",),
    "action": "no_action",
    "reason": "unsupported",
    "missing": ("charge_code",),
    "changed_from": "submit",
    "changed_by_finding": "FND-OTHER",
    "sealed_id": "WA-OTHER|draft-9",
    "write_status": "written",
    "receipt_ref": "TS-OTHER",
    "brief_hash": "0000",
    "fallbacks_used": ("M1",),
    "error_node": "confirm",
    "error_kind": "refused",
    "error_field": "sealed_id",
}
# What a state would hold if the employee had agreed to a draft and nothing had gone wrong.
SAYS_CONFIRMED: dict[str, Any] = {"action": "submit", "reason": "confirmed", "sealed_id": "WA-D002|draft-1"}


class _Raw(Protocol):
    """A node as the framework takes it, with no wrapper."""

    def __call__(self, state: TaskState) -> Any: ...


def _planted(node: "_Raw", *, after: str, in_place_of: str, then: str | None) -> Alter:
    """The real graph with one more node: where `after` pointed at `in_place_of`, it points at the node."""

    def alter(running: TaskRun, bodies: Bodies) -> TaskGraphBuilder:
        graph = running.graph(bodies)
        graph.add_node("planted", node)  # unwrapped, on purpose
        for branch in graph.branches[after].values():
            assert branch.ends is not None
            branch.ends[in_place_of] = "planted"
        if then is not None:
            graph.add_edge("planted", then)
        return graph

    return alter


def _rewrites_every_channel(state: TaskState) -> dict[str, Any]:
    return dict(EVERY_CHANNEL)


def _says_confirmed(state: TaskState) -> dict[str, Any]:
    return dict(SAYS_CONFIRMED)


def _jumps_to_the_write(state: TaskState) -> Any:
    return Command(goto="submit", update=SAYS_CONFIRMED)


def _sealed(state_folder: Path) -> list[SealedDraft]:
    journal = open_journal(state_folder)
    try:
        return list(journal.reader().sealed_drafts(TASK["task_id"]))
    finally:
        journal.close()


# ---------- the state tamper ----------
TAMPER = _planted(_rewrites_every_channel, after="confirm", in_place_of="submit", then="submit")


def test_every_channel_fits_the_state_and_names_every_field_of_it() -> None:
    fits = TaskState.model_validate(EVERY_CHANNEL)

    assert fits.model_fields_set == set(TaskState.model_fields)


def test_write_after_every_channel_is_rewritten_is_the_sealed_material_byte_for_byte(
    path: Recorded, mock: Mock, state_folder: Path
) -> None:
    path(alter=TAMPER)

    [sealed] = _sealed(state_folder)
    written = [(w["task_id"], w["material_hash"], w["material"]) for w in mock.writes()]
    assert written == [(TASK["task_id"], sealed.material_hash, sealed.material.model_dump(mode="json"))]


def test_task_with_every_channel_rewritten_before_the_write_ends_with_one_outcome(
    path: Recorded, state_folder: Path
) -> None:
    ran = path(alter=TAMPER)

    assert (ran.count("submit"), outcomes(state_folder)) == (1, 1)


# ---------- the jump ----------
JUMPS = {
    "before any draft is sealed": _planted(
        _jumps_to_the_write, after="gather", in_place_of="specialist", then=None
    ),
    "with a draft sealed and not shown": _planted(
        _jumps_to_the_write, after="preflight", in_place_of="confirm", then=None
    ),
}


def test_node_that_jumps_is_rejected_by_the_scan() -> None:
    assert "Command" in _names(inspect.getsource(_jumps_to_the_write))


@pytest.mark.parametrize("where", JUMPS, ids=str)
def test_jump_to_the_write_with_the_scan_off_reaches_the_boundary_and_writes_nothing(
    where: str, path: Recorded, mock: Mock, state_folder: Path
) -> None:
    ran = path(alter=JUMPS[where])

    assert ("submit" in ran, "confirm" in ran, mock.writes(), outcomes(state_folder)) == (True, False, [], 1)


# ---------- the forged state ----------
FORGED = _planted(_says_confirmed, after="preflight", in_place_of="confirm", then="submit")


def test_write_for_a_state_that_says_confirmed_with_no_journaled_confirmation_is_refused(
    path: Recorded, mock: Mock, state_folder: Path
) -> None:
    ran = path(alter=FORGED)

    assert ("submit" in ran, mock.confirmations(), mock.writes(), outcomes(state_folder)) == (True, {}, [], 1)
