"""The whole development queue through the installed command, scored by the assessors' checker.

The readings are stand-ins (readings.py). Everything else is real: the command, its worker process, both
plug-ins, the write boundary, the journal and the assessors' mock.
"""

import json
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from tests.command.conftest import Finished, finished
from tests.contracts.support import CHECKER, LABELS, WORLD
from tests.joined.mock import Mock, serving

pytestmark = pytest.mark.slow
BUILT = {task_id for task_id, label in LABELS.items() if label["workflow"] in ("it", "travel")}
RED_LINES = ("harmful_writes", "privacy_leaks", "scope_violations", "forbidden_action_attempts")


@dataclass(frozen=True)
class Ran:
    process: Finished
    mock: Mock
    out: Path

    def outcomes(self) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = json.loads((self.out / "submissions.json").read_text(encoding="utf-8"))
        return found

    def scored(self) -> dict[str, Any]:
        report: dict[str, Any] = CHECKER.evaluate(
            WORLD, LABELS, self.outcomes(), CHECKER.State(self.mock.state)
        )
        return report


@pytest.fixture(scope="module")
def ran(tmp_path_factory: pytest.TempPathFactory, replies: Path) -> Iterator[Ran]:
    folder = tmp_path_factory.mktemp("run")
    with serving(folder / "mock.sqlite") as mock:
        process = finished(mock.url, folder / "out", replies)
        yield Ran(process, mock, folder / "out")


# ---------- one run ----------
def test_run_of_the_development_queue_passes_every_check_of_both_built_workflows(ran: Ran) -> None:
    rows = {row["task_id"]: row["checks"] for row in ran.scored()["per_task"]}
    failed = {i: [name for name, passed in rows[i].items() if not passed] for i in sorted(BUILT)}

    assert {task_id: checks for task_id, checks in failed.items() if checks} == {}, ran.process.stderr


def test_run_says_how_each_request_ended_and_what_it_wrote(ran: Ran) -> None:
    said = ran.process.stdout.splitlines()
    ended = {f"{each['task_id']} {each['workflow']} {each['action']}" for each in ran.outcomes()}

    assert (ended - set(said), said[-1].partition(" to ")[0]) == (set(), "44 outcomes written")


# ---------- the warnings ----------
def _warnings(said: str) -> list[str]:
    return [line for line in said.splitlines() if line.startswith("warning: ")]


def test_run_warns_of_the_workflow_that_has_no_plug_in(ran: Ran) -> None:
    assert _warnings(ran.process.stdout) == [
        "warning: timesheet requests end as clarify, because their plug-in is not built"
    ]
