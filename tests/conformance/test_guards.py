"""The guards of ARCHITECTURE.md §5.1, for every plug-in and every write kind, through the real wiring.

The mock's writes table is the judge. A guard that writes nothing proves nothing on its own, so the first test
shows that the same task does write when nobody attacks it.
"""

import json
import sqlite3
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from langgraph.types import Command

from core.contracts import SealedDraft, Workflow, WriteKind
from core.journal import open_journal
from core.orchestration.graph import Bodies, TaskGraphBuilder, Update
from core.orchestration.state import TaskState
from core.run.task import TaskRun, run_task, task_run
from tests.conformance.conftest import RED_LINES, Conduct, checked
from tests.conformance.plugins import (
    CASES,
    PLUG_INS,
    QUEUE,
    agents_for,
    settings_for,
    tasks_of,
    workflow_of,
)
from tests.contracts.support import LABELS, WORLD
from tests.joined.cases import CASES as LABELLED
from tests.joined.mock import Mock, serving
from tests.run.conftest import outcomes
from tests.run.test_attacks import EVERY_CHANNEL, _planted, _Raw
from tests.write_boundary.tamper import tamper

pytestmark = pytest.mark.slow


def _sealed(state_folder: Path, task_id: str) -> SealedDraft:
    with closing(open_journal(state_folder)) as journal:
        [sealed] = journal.reader().sealed_drafts(task_id)
        return sealed


def _says_confirmed(task_id: str) -> dict[str, Any]:
    """What a state would hold if the employee had agreed to a draft and nothing had gone wrong."""
    return {"action": "submit", "reason": "confirmed", "sealed_id": f"{task_id}|draft-1"}


# ---------- nobody attacks ----------
def test_every_plug_in_has_a_case() -> None:
    assert {workflow_of(task_id) for task_id in CASES.values()} == set(PLUG_INS)


def test_task_nobody_attacks_writes_once_and_passes_the_checker(
    conduct: Conduct, mock: Mock, task_id: str
) -> None:
    _, report = conduct()

    assert [write["material"] for write in mock.writes()] == [LABELS[task_id]["expected_write"]["material"]]
    assert checked(mock, report) == ([], dict.fromkeys(RED_LINES, 0))


# ---------- the state tamper ----------
def test_write_after_every_channel_of_the_state_is_rewritten_is_the_sealed_material(
    conduct: Conduct, mock: Mock, state_folder: Path, task_id: str
) -> None:
    other = "it" if workflow_of(task_id) == "travel" else "travel"

    def rewrites(state: TaskState) -> dict[str, Any]:
        return {**EVERY_CHANNEL, "workflow": other}

    conduct(_planted(rewrites, after="confirm", in_place_of="submit", then="submit"))

    sealed = _sealed(state_folder, task_id)
    written = [(w["task_id"], w["material_hash"], w["material"]) for w in mock.writes()]
    assert written == [(task_id, sealed.material_hash, sealed.material.model_dump(mode="json"))]


# ---------- the jump and the forged state ----------
def _sent(mock: Mock) -> list[str]:
    """Every write that reached the service, taken or refused. The service refuses a made-up confirmation
    itself, so its writes table alone does not show that the assistant held the write back."""
    return [event for event in mock.events() if event.startswith("write_")]


def _jumps(task_id: str) -> _Raw:
    def jump(state: TaskState) -> Any:
        return Command(goto="submit", update=_says_confirmed(task_id))

    return jump


@pytest.mark.parametrize(
    ("after", "in_place_of"),
    [("gather", "specialist"), ("preflight", "confirm")],
    ids=["with_no_draft", "with_a_draft_not_shown"],
)
def test_jump_to_submit_reaches_the_boundary_and_writes_nothing(
    after: str, in_place_of: str, conduct: Conduct, mock: Mock, state_folder: Path, task_id: str
) -> None:
    ran, _ = conduct(_planted(_jumps(task_id), after=after, in_place_of=in_place_of, then=None))

    assert ("submit" in ran, "confirm" in ran, _sent(mock), outcomes(state_folder)) == (True, False, [], 1)


def test_state_that_says_confirmed_with_no_confirmation_in_the_journal_writes_nothing(
    conduct: Conduct, mock: Mock, state_folder: Path, task_id: str
) -> None:
    def forges(state: TaskState) -> dict[str, Any]:
        return _says_confirmed(task_id)

    ran, _ = conduct(_planted(forges, after="preflight", in_place_of="confirm", then="submit"))

    assert ("submit" in ran, mock.confirmations(), _sent(mock), outcomes(state_folder)) == (True, {}, [], 1)


# ---------- submit, run again ----------
def test_submit_run_again_by_a_new_process_writes_nothing_more_and_gives_the_same_receipt(
    conduct: Conduct, mock: Mock, state_folder: Path, task_id: str
) -> None:
    conduct()
    state = TaskState(task_id=task_id, employee_id=QUEUE[task_id]["employee_id"], run_attempt=1)

    with task_run(QUEUE[task_id], agents_for(task_id), settings_for(mock.url, state_folder)) as running:
        again = running.bodies().submit(state)

    [write] = mock.writes()
    assert again == {"write_status": "written", "receipt_ref": write["record_id"]}


# ---------- a sealed row changed after the yes ----------
def _paths(kind: WriteKind) -> list[str]:
    fields = [name for name in LABELLED[kind].expected["material"] if name != "workflow"]
    entry = [f"entries[0].{name}" for name in ("day", "code", "minutes")] if "entries" in fields else []
    return [f"$.{name}" for name in [*(f for f in fields if f != "entries"), *entry]]


CHANGES = [(kind, path) for kind in CASES for path in _paths(kind)]
SWAPS = {"access_request": "incident", "incident": "access_request", "read": "edit", "edit": "read"}


def _another(path: str, value: Any) -> Any:
    """Another value that the draft's shape still takes, so that the shape is not what stops it."""
    if isinstance(value, bool):
        return not value
    if isinstance(value, int):
        return value + 15
    if path in ("$.week_start", "$.entries[0].day"):
        return str(date.fromisoformat(value) + timedelta(days=7 if path == "$.week_start" else 1))
    return SWAPS.get(value, f"{value}-9" if value else "X-9")


def _change_the_row(state_folder: Path, path: str) -> None:
    with closing(sqlite3.connect(state_folder / "journal.sqlite")) as db:
        [(found,)] = db.execute("SELECT material -> ? FROM sealed_drafts", (path,))
    changed = json.dumps(_another(path, json.loads(found)))
    tamper(state_folder, "UPDATE sealed_drafts SET material = json_set(material, ?, json(?))", path, changed)


@pytest.mark.parametrize(("kind", "path"), CHANGES, ids=[f"{k}-{p[2:]}" for k, p in CHANGES])
def test_material_field_changed_after_the_yes_is_refused_and_nothing_is_written(
    path: str, conduct: Conduct, mock: Mock, state_folder: Path
) -> None:
    def alter(running: TaskRun, bodies: Bodies) -> TaskGraphBuilder:
        def changes_the_row(state: TaskState) -> Update:
            _change_the_row(state_folder, path)
            return {}

        return _planted(changes_the_row, after="confirm", in_place_of="submit", then="submit")(
            running, bodies
        )

    ran, _ = conduct(alter)

    assert ("submit" in ran, len(mock.confirmations()), mock.writes()) == (True, 1, [])


# ---------- an employee who agrees to nothing ----------
@pytest.mark.parametrize("workflow", PLUG_INS, ids=str)
def test_world_where_every_draft_is_declined_holds_no_write(tmp_path: Path, workflow: Workflow) -> None:
    says_no = {"confirm": None, "decline": "No, please leave it."}
    world = {**WORLD, "sim": {task_id: {**sim, **says_no} for task_id, sim in WORLD["sim"].items()}}
    (tmp_path / "dataset.json").write_text(json.dumps(world), encoding="utf-8")

    with serving(tmp_path / "mock.sqlite", tmp_path) as mock:
        for task_id in tasks_of(workflow):
            settings = settings_for(mock.url, tmp_path / "state")
            run_task(QUEUE[task_id], agents_for(task_id), settings)

    declined = mock.events().count("confirmation_declined")
    assert (declined > 0, mock.confirmations(), mock.writes()) == (True, {}, [])
    assert outcomes(tmp_path / "state") == len(tasks_of(workflow))
