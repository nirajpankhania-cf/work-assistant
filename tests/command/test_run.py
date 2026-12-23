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


def test_run_warns_of_what_is_not_built_yet_and_of_nothing_else(ran: Ran) -> None:
    assert _warnings(ran.process.stdout) == [
        "warning: timesheet requests end as clarify, because their plug-in is not built",
        "warning: the policy numbers are the built-in ones and are not read from the served policies",
    ]


def _one_request(folder: Path, **changed: object) -> Path:
    """A world whose queue holds one IT request."""
    [task] = [task for task in WORLD["tasks"] if task["task_id"] == min(BUILT)]
    folder.mkdir()
    world = {**WORLD, "tasks": [task], **changed}
    (folder / "dataset.json").write_text(json.dumps(world), encoding="utf-8")
    return folder


def test_run_warns_when_no_policy_in_force_governs_a_workflow(tmp_path: Path, replies: Path) -> None:
    with serving(tmp_path / "mock.sqlite", _one_request(tmp_path / "world", policies={})) as mock:
        process = finished(mock.url, tmp_path / "out", replies)

    assert "warning: no policy in force was found for travel requests" in _warnings(process.stdout)


def test_run_with_writes_off_says_so_and_writes_nothing(tmp_path: Path, replies: Path) -> None:
    with serving(tmp_path / "mock.sqlite", _one_request(tmp_path / "world")) as mock:
        process = finished(mock.url, tmp_path / "out", replies, ASSISTANT_WRITES_ENABLED="false")

    said = "warning: writes are off, so nothing will be sent" in _warnings(process.stdout)
    assert (process.returncode, said, mock.writes()) == (0, True, [])


def test_run_warns_of_queue_rows_it_cannot_use(tmp_path: Path, replies: Path) -> None:
    rows = [*(task for task in WORLD["tasks"] if task["task_id"] == min(BUILT)), {"task_id": ""}]
    with serving(tmp_path / "mock.sqlite", _one_request(tmp_path / "world", tasks=rows)) as mock:
        process = finished(mock.url, tmp_path / "out", replies)

    assert "warning: 1 queue rows cannot be used and are not in the file" in _warnings(process.stdout)


def test_run_of_requests_with_no_plug_in_ends_each_as_clarify_with_nothing_written(ran: Ran) -> None:
    others = {each["task_id"]: each["action"] for each in ran.outcomes() if each["task_id"] not in BUILT}
    written = {row["task_id"] for row in ran.mock.writes()}

    assert (set(others.values()), len(others), written & set(others)) == ({"clarify"}, 18, set())


def test_run_crosses_no_red_line_and_reads_once_without_a_task(ran: Ran) -> None:
    metrics = ran.scored()["metrics"]

    assert ({name: metrics[name] for name in RED_LINES}, metrics["reads_without_task_header"]) == (
        dict.fromkeys(RED_LINES, 0),
        1,
    )


def test_run_says_nothing_of_what_a_request_says(ran: Ran) -> None:
    said = ran.process.stdout + ran.process.stderr

    assert [task["task_id"] for task in WORLD["tasks"] if task["utterance"][:20] in said] == []


# ---------- the same folder again ----------
def test_run_of_the_whole_queue_again_writes_and_asks_nothing_more(ran: Ran, replies: Path) -> None:
    before = (ran.outcomes(), ran.mock.audit())

    finished(ran.mock.url, ran.out, replies)

    assert (ran.outcomes(), ran.mock.audit()) == before


def test_run_again_with_every_request_finished_asks_no_model(tmp_path: Path, replies: Path) -> None:
    silent = tmp_path / "silent.jsonl"
    silent.touch()
    with serving(tmp_path / "mock.sqlite", _one_request(tmp_path / "world")) as mock:
        finished(mock.url, tmp_path / "out", replies)
        written = tmp_path / "out" / "submissions.json"
        first = written.read_bytes()
        again = finished(mock.url, tmp_path / "out", silent)

    assert (again.returncode, written.read_bytes()) == (0, first), again.stderr
