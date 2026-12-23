"""The time limit of a task (ARCHITECTURE.md §8.3) is asked before each step that can still be left out.

The bodies are scripted. What ran is the verdict: a node that the limit stopped is not in the list.
"""

from collections.abc import Sequence
from pathlib import Path

import pytest

from core.orchestration.graph import Update
from core.orchestration.state import TaskState
from tests.orchestration.graphs import PLANNED, Reply, Script, run

ENDED: Update = {"action": "clarify", "reason": "time_limit"}
ENDING = ["route", "verify", "message", "report"]
NEED: Update = {"proposal_id": "proposal-1", "need_ids": ("event:EV-1",)}
OPENING = ["frame", "gather", "specialist"]
# The step the time ran out before, and what had run by then.
BEFORE: dict[str, list[str]] = {
    "frame": [],
    "gather": OPENING[:1],
    "specialist": OPENING[:2],
    "ask": OPENING,
    "preflight": [*OPENING, "route"],
    "confirm": [*OPENING, "route", "preflight"],
    "submit": [*OPENING, "route", "preflight", "confirm"],
}


def _late_before(tmp_path: Path, step: str) -> tuple[Script, TaskState]:
    """The time runs out in the last step before this one."""
    routes: Sequence[Reply] = [PLANNED, ENDED] if "route" in BEFORE[step] else [ENDED]
    script = Script(specialist=[NEED if step == "ask" else {"proposal_id": "proposal-1"}], route=routes)
    ended = run(script, tmp_path / "c.sqlite", is_late=lambda: script.ran == BEFORE[step])
    return script, ended


@pytest.mark.parametrize("step", BEFORE, ids=str)
def test_step_the_time_runs_out_before_is_not_run_and_the_task_goes_to_route(
    tmp_path: Path, step: str
) -> None:
    script, _ = _late_before(tmp_path, step)

    assert script.ran == [*BEFORE[step], *ENDING]


@pytest.mark.parametrize("step", BEFORE, ids=str)
def test_step_the_time_runs_out_before_is_named_in_the_state_as_out_of_time(
    tmp_path: Path, step: str
) -> None:
    _, ended = _late_before(tmp_path, step)

    assert (ended.error_node, ended.error_kind) == (step, "timeout")


def test_task_that_is_late_from_its_first_step_on_is_still_routed_and_reported(tmp_path: Path) -> None:
    script = Script(route=[ENDED])

    run(script, tmp_path / "c.sqlite", is_late=lambda: True)

    assert script.ran == ENDING
