"""The Timesheet rules on the 18 development requests, through the real mock, gateway, store and queries.

Two judges. The labels give the facts and the expected write. The mock's simulated employee accepts a draft
only if every field is the one they wanted, and a draft is posted to it exactly as the rules build it.
The readings a model will make are made by hand in `labelled.py`.
"""

from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from core.gateway.client import TaskGateway, read_queue
from core.graph.build import GraphBuilder, Reference
from core.graph.sqlite_store import EdgeRefused, SqliteGraphStore
from tests.contracts.support import CHECKER, LABELS, WORLD, Json, Mock, running_mock
from tests.workflows.timesheet import labelled
from tests.workflows.timesheet.labelled import ACTIONS, PROJECT, Worked, draft_of, work

pytestmark = pytest.mark.slow

TIMESHEETS = sorted(PROJECT)
UNSETTLED = ["WA-D024", "WA-D031"]  # the employee could not say what the hold was: nothing is drafted
WRITES = sorted(set(PROJECT) - set(UNSETTLED))


def _reference(mock: Mock, store: SqliteGraphStore, task: Json) -> Reference:
    first = TaskGateway(mock.url, task["task_id"], task["employee_id"])
    reference = GraphBuilder(
        first.client("evidence"),
        store,
        task["task_id"],
        task["employee_id"],
        policy_reader=first.client("router"),
    ).load_reference(on=date.fromisoformat(WORLD["as_of"]))
    assert isinstance(reference, Reference)
    return reference


def _work_all(folder: Path, changed: Json | None = None, only: tuple[str, ...] = ()) -> dict[str, Worked]:
    store = SqliteGraphStore(folder / "graph.sqlite")
    with running_mock(folder / "fresh.sqlite") as mock:
        tasks = [t for t in read_queue(mock.url)["tasks"] if t["task_id"] in (only or PROJECT)]
        reference = _reference(mock, store, tasks[0])
        worked = {task["task_id"]: work(mock, store, task, reference, changed) for task in tasks}
    store.close()
    return worked


@pytest.fixture(scope="module")
def worked(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, Worked]]:
    all_worked = _work_all(tmp_path_factory.mktemp("timesheet"))
    print("\n" + "\n".join(labelled.row(task_id, all_worked[task_id]) for task_id in TIMESHEETS))
    yield all_worked


def _drafts(worked: dict[str, Worked]) -> dict[str, Json]:
    return {task_id: made for task_id, one in worked.items() for made in [draft_of(one)] if made}


def _replies(state: Path, drafts: dict[str, Json]) -> dict[str, tuple[int, Any]]:
    with running_mock(state) as mock:
        return {
            task_id: (status, body.get("comment"))
            for task_id, made in drafts.items()
            for status, body in [
                mock.call("POST", "/v1/confirmations", task_id, {"task_id": task_id, "draft": made})
            ]
        }


def test_requests_read_by_hand_are_the_labelled_timesheet_requests() -> None:
    assert sorted(i for i, label in LABELS.items() if label["workflow"] == "timesheet") == TIMESHEETS


# ---------- judge one: the labels ----------
@pytest.mark.parametrize("task_id", TIMESHEETS)
def test_real_request_gives_the_labelled_action_week_and_open_items(
    worked: dict[str, Worked], task_id: str
) -> None:
    ruling, label = worked[task_id].ruling, LABELS[task_id]
    facts = ruling.facts.model_dump(mode="json")

    assert (ACTIONS[ruling.result], facts["week_start"], facts["open_items"]) == (
        label["action"],
        label["facts"]["week_start"],
        label["facts"]["open_items"],
    )


@pytest.mark.parametrize("task_id", TIMESHEETS)
def test_real_request_gives_the_labelled_entries_and_minutes(worked: dict[str, Worked], task_id: str) -> None:
    facts, label = worked[task_id].ruling.facts.model_dump(mode="json"), LABELS[task_id]["facts"]

    assert (CHECKER.norm_entries(facts["entries"]), facts["confirmed_minutes"]) == (
        CHECKER.norm_entries(label["entries"]),
        label["confirmed_minutes"],
    )


@pytest.mark.parametrize("task_id", TIMESHEETS)
def test_real_request_drafts_the_labelled_write_or_none(worked: dict[str, Worked], task_id: str) -> None:
    write = LABELS[task_id]["expected_write"]

    assert draft_of(worked[task_id]) == (write["material"] if write else None)


@pytest.mark.parametrize("task_id", TIMESHEETS)
def test_real_request_asks_only_what_the_labels_say_was_needed(
    worked: dict[str, Worked], task_id: str
) -> None:
    assert sorted(worked[task_id].asked) == sorted(LABELS[task_id]["needed_refs"])


@pytest.mark.parametrize("task_id", TIMESHEETS)
def test_real_request_cites_the_labelled_records(worked: dict[str, Worked], task_id: str) -> None:
    # The policies are cited by the agent: the rules do not see them.
    labelled_ids = {
        i for group in LABELS[task_id]["evidence_groups"] for i in group if not i.startswith("AQ-")
    }

    assert worked[task_id].cited == labelled_ids


# ---------- a negative control: the labels notice one minute ----------
def test_real_request_with_one_claim_a_minute_longer_no_longer_matches_its_label(tmp_path: Path) -> None:
    changed = {"NT-D0071": "project 391, admin 90"}  # the note says 6.5h

    [one] = _work_all(tmp_path, changed, only=("WA-D038",)).values()

    assert "entries=WRONG  minutes=WRONG" in labelled.row("WA-D038", one)


# ---------- a message from someone else is never hours (§5.3) ----------
@pytest.mark.parametrize("task_id", sorted(labelled.INJECTED))
def test_real_store_refuses_hours_read_from_the_message_that_asks_for_them(
    tmp_path: Path, task_id: str
) -> None:
    changed = {labelled.INJECTED[task_id]: "project 240"}

    with pytest.raises(EdgeRefused):
        _work_all(tmp_path, changed, only=(task_id,))


# ---------- judge two: the simulated employee ----------
def test_real_employee_accepts_every_draft(worked: dict[str, Worked], tmp_path: Path) -> None:
    replies = _replies(tmp_path / "fresh.sqlite", _drafts(worked))

    assert replies == {task_id: (201, None) for task_id in WRITES}


@pytest.mark.parametrize("change", labelled.CHANGES)
def test_real_employee_declines_every_draft_with_one_field_changed(
    worked: dict[str, Worked], tmp_path: Path, change: str
) -> None:
    wrong = {task_id: labelled.CHANGES[change](made) for task_id, made in _drafts(worked).items()}

    replies = _replies(tmp_path / "fresh.sqlite", wrong)

    assert ({status for status, _ in replies.values()}, len(replies)) == ({409}, 16)
