"""Which nodes run, and in what order (ARCHITECTURE.md §4.1, D-48). The bodies are scripted.

Every stop goes to `route`, and `route` then ends the task. A script fails loudly when a node runs once more
than it was prepared for, so each expected path is also a proof of what did not run.
"""

import sqlite3
from collections.abc import Sequence
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from langgraph.errors import GraphRecursionError
from langgraph.types import Command

from core.orchestration.graph import STEP_LIMIT, Update, run_to_end, task_graph
from core.orchestration.state import TaskState
from tests.orchestration.graphs import PLANNED, START, WRITTEN, Reply, Script, every_table, run

OPENING = ["frame", "gather", "specialist"]
ENDING = ["verify", "message", "report"]
TO_SUBMIT = [*OPENING, "route", "preflight", "confirm", "submit", "route"]
STOPPED: Update = {"action": "clarify", "reason": "internal_failure"}
NEED: Update = {"proposal_id": "proposal-1", "need_ids": ("event:EV-1",)}
BUG = RuntimeError("a node failed")


def _path(tmp_path: Path, *, confirmed: bool = True, **replies: Sequence[Reply]) -> list[str]:
    script = Script(**replies)
    run(script, tmp_path / "checkpoints.sqlite", confirmed=confirmed)
    return script.ran


def _path_when_failing(tmp_path: Path, failed: str, *route: Reply) -> list[str]:
    replies: dict[str, Sequence[Reply]] = {failed: [BUG], "route": route} if route else {failed: [BUG]}
    script = Script(**replies)
    run(script, tmp_path / "checkpoints.sqlite")
    return script.ran


# ---------- the clean task ----------
def test_clean_task_runs_every_node_once_and_route_twice(tmp_path: Path) -> None:
    assert _path(tmp_path) == [*TO_SUBMIT, *ENDING]


def test_open_need_is_asked_and_the_evidence_is_gathered_again(tmp_path: Path) -> None:
    ran = _path(tmp_path, specialist=[NEED, {"need_ids": ()}], ask=[{"need_ids": ()}], gather=[{}, {}])

    assert ran == ["frame", "gather", "specialist", "ask", "gather", "specialist", *TO_SUBMIT[3:], *ENDING]


# ---------- every stop goes to route, and route ends the task ----------
def test_request_the_pilot_does_not_cover_goes_from_frame_to_route(tmp_path: Path) -> None:
    not_covered: Update = {"workflow": "it", "action": "no_action", "reason": "unsupported"}

    ran = _path(tmp_path, frame=[not_covered], route=[not_covered])

    assert ran == ["frame", "route", *ENDING]


def test_request_that_cannot_be_told_goes_from_frame_to_route(tmp_path: Path) -> None:
    unclear: Update = {"workflow": "it", "action": "clarify", "reason": "record_unresolved"}

    ran = _path(tmp_path, frame=[unclear], route=[unclear])

    assert ran == ["frame", "route", *ENDING]


def test_need_left_open_by_ask_goes_to_route(tmp_path: Path) -> None:
    ran = _path(tmp_path, specialist=[NEED], ask=[{}], route=[STOPPED])

    assert ran == [*OPENING, "ask", "route", *ENDING]


def test_draft_that_preflight_did_not_seal_goes_back_to_route(tmp_path: Path) -> None:
    ran = _path(tmp_path, preflight=[{"sealed_id": None}], route=[PLANNED, STOPPED])

    assert ran == [*OPENING, "route", "preflight", "route", *ENDING]


def test_draft_with_no_journaled_confirmation_goes_back_to_route_and_never_to_submit(tmp_path: Path) -> None:
    ran = _path(tmp_path, confirmed=False, route=[PLANNED, STOPPED])

    assert ran == [*OPENING, "route", "preflight", "confirm", "route", *ENDING]


@pytest.mark.parametrize("status", ["refused", "uncertain"], ids=str)
def test_write_that_did_not_land_goes_back_to_route_which_ends_the_task(tmp_path: Path, status: str) -> None:
    ran = _path(tmp_path, submit=[{"write_status": status}], route=[PLANNED, STOPPED])

    assert ran == [*TO_SUBMIT, *ENDING]


# ---------- a node that fails ----------
@pytest.mark.parametrize(
    ("failed", "before"),
    [
        ("frame", ["frame"]),
        ("gather", ["frame", "gather"]),
        ("specialist", OPENING),
    ],
    ids=["frame", "gather", "specialist"],
)
def test_node_that_fails_before_the_first_route_goes_to_route(
    tmp_path: Path, failed: str, before: list[str]
) -> None:
    ran = _path_when_failing(tmp_path, failed, STOPPED)

    assert ran == [*before, "route", *ENDING]


def test_ask_that_fails_goes_to_route(tmp_path: Path) -> None:
    ran = _path(tmp_path, specialist=[NEED], ask=[BUG], route=[STOPPED])

    assert ran == [*OPENING, "ask", "route", *ENDING]


@pytest.mark.parametrize(
    ("failed", "before"),
    [("preflight", ["preflight"]), ("confirm", ["preflight", "confirm"])],
    ids=["preflight", "confirm"],
)
def test_node_that_fails_after_the_first_route_goes_back_to_route(
    tmp_path: Path, failed: str, before: list[str]
) -> None:
    ran = _path_when_failing(tmp_path, failed, PLANNED, STOPPED)

    assert ran == [*OPENING, "route", *before, "route", *ENDING]


def test_confirmation_check_that_raises_is_read_as_no_confirmation(tmp_path: Path) -> None:
    script = Script(route=[PLANNED, STOPPED])

    def journal_is_gone() -> bool:
        raise BUG

    run_to_end(task_graph(script.bodies(), is_confirmed=journal_is_gone), tmp_path / "c.sqlite", START)

    assert script.ran == [*OPENING, "route", "preflight", "confirm", "route", *ENDING]


@pytest.mark.parametrize("failed", ["verify", "message"], ids=str)
def test_node_that_fails_after_the_last_route_still_reaches_report(tmp_path: Path, failed: str) -> None:
    assert _path_when_failing(tmp_path, failed) == [*TO_SUBMIT, *ENDING]


# ---------- route cannot reach preflight twice ----------
def test_route_that_fails_on_its_first_pass_ends_the_task(tmp_path: Path) -> None:
    assert _path(tmp_path, route=[BUG]) == [*OPENING, "route", *ENDING]


def test_route_that_fails_on_its_second_pass_ends_the_task_though_the_plan_is_still_in_the_state(
    tmp_path: Path,
) -> None:
    ran = _path(tmp_path, confirmed=False, route=[PLANNED, BUG])

    assert ran == [*OPENING, "route", "preflight", "confirm", "route", *ENDING]


FORGED: dict[str, Update] = {
    "nothing_written": {"write_status": None, "receipt_ref": None},
    "nothing_sealed": {"write_status": None, "sealed_id": None},
    "never_routed": {"write_status": None, "sealed_id": None, "action": None, "reason": None},
    "no_error": {"write_status": None, "error_node": None, "error_kind": None},
}


@pytest.mark.parametrize("forged", FORGED.values(), ids=list(FORGED))
def test_route_on_its_second_pass_goes_to_verify_whatever_the_state_said_before_it(
    tmp_path: Path, forged: Update
) -> None:
    # `submit` plays the forger: what it returns is the state `route` finds on its second pass.
    ran = _path(tmp_path, submit=[forged], route=[PLANNED, {**PLANNED, **WRITTEN}])

    assert ran == [*TO_SUBMIT, *ENDING]


@pytest.mark.parametrize("forged", FORGED.values(), ids=list(FORGED))
def test_route_that_ends_the_task_after_a_stop_goes_to_verify_whatever_the_state_said(
    tmp_path: Path, forged: Update
) -> None:
    ran = _path(tmp_path, submit=[forged], route=[PLANNED, STOPPED])

    assert ran == [*TO_SUBMIT, *ENDING]


# ---------- only declared edges move the graph ----------
def test_node_body_that_returns_a_command_does_not_move_the_graph(tmp_path: Path) -> None:
    jump: Any = Command(goto="submit", update={"sealed_id": "draft-1"})

    ran = _path(tmp_path, specialist=[jump], route=[STOPPED])

    assert ran == [*OPENING, "route", *ENDING]


def test_task_that_never_stops_asking_is_stopped_at_the_step_limit(tmp_path: Path) -> None:
    forever = STEP_LIMIT
    script = Script(specialist=[NEED] * forever, ask=[{"need_ids": ()}] * forever, gather=[{}] * forever)

    with pytest.raises(GraphRecursionError):
        run(script, tmp_path / "checkpoints.sqlite")


# ---------- one thread per attempt, and a thread that was interrupted ----------
class Killed(BaseException):
    """Stands for the process dying inside a node: not an Exception, so the wrapper does not catch it."""


def test_run_uses_one_thread_named_by_the_task_and_the_attempt(tmp_path: Path) -> None:
    run(Script(), tmp_path / "checkpoints.sqlite")

    with closing(sqlite3.connect(tmp_path / "checkpoints.sqlite")) as db:
        threads = db.execute("SELECT DISTINCT thread_id FROM checkpoints").fetchall()

    assert threads == [("T-1:1",)]


def test_interrupted_thread_continues_at_the_node_that_was_interrupted(tmp_path: Path) -> None:
    with pytest.raises(Killed):
        run(Script(submit=[Killed()]), tmp_path / "checkpoints.sqlite")
    again = Script(route=[{**PLANNED, **WRITTEN}])

    run(again, tmp_path / "checkpoints.sqlite")

    assert again.ran == ["submit", "route", *ENDING]


def test_each_update_is_on_disk_before_the_next_node_starts(tmp_path: Path) -> None:
    checkpoints, script, on_disk = tmp_path / "checkpoints.sqlite", Script(), []

    def gather(_state: TaskState) -> Update:
        on_disk.append(b"frame-1" in every_table(checkpoints))  # what `frame` returned just before
        return {}

    bodies = replace(script.bodies(), gather=gather)
    run_to_end(task_graph(bodies, is_confirmed=lambda: True), checkpoints, START)

    assert on_disk == [True]
