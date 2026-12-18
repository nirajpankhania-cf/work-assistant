"""The IT rules on the 12 development requests, through the real mock, gateway and graph store.

Two judges. The labels give the facts. The mock's simulated employee accepts a draft only if every field is
the one they wanted, and a draft is posted to it exactly as the rules build it.

The resource words, the level and the history are read by hand from the request and the employee's own
messages, as the reader will read them. Everything else comes from the service.
"""

from pathlib import Path
from typing import Any

import pytest

from tests.contracts.support import LABELS, Json, running_mock
from tests.workflows.it.real import ACTIONS, Reading, Settled, settle_all
from workflows.it.rules import draft

pytestmark = pytest.mark.slow

READ_BY_HAND: dict[str, Reading] = {
    "WA-D003": ("Meadowbridge project files", "read", "never_had"),
    "WA-D008": ("Ivory Workspace", "edit", "never_had"),
    "WA-D018": ("Saltmarsh Shared Drive", "read", "worked_before"),
    "WA-D022": ("Ivory Workspace", "edit", "never_tried"),
    "WA-D023": ("Larkfield project files", "edit", "never_had"),
    "WA-D025": ("Saltmarsh project files", "edit", "never_had"),
    "WA-D029": ("Copperline Repository", "edit", "never_had"),
    "WA-D033": ("Larkfield Dashboards", "edit", "worked_before"),
    "WA-D034": ("Copperline Repository", "read", "never_had"),
    "WA-D035": ("Meadowbridge Workspace", "edit", "never_had"),
    "WA-D039": ("Saltmarsh Shared Drive", "read", "never_had"),
    "WA-D040": ("Ivory Workspace", "edit", "never_had"),
}
WRITES = sorted(set(READ_BY_HAND) - {"WA-D022"})  # access never tried: nothing is drafted
OTHER: dict[str, str] = {
    "employee_id": "E-D001",
    "ticket_type": "",  # swapped below
    "resource_id": "RES-D99",
    "access_level": "",
    "queue": "Some other queue",
    "existing_ticket": "IT-9999",
}
SWAPPED = {"read": "edit", "edit": "read", "access_request": "incident", "incident": "access_request"}


@pytest.fixture(scope="module")
def settled(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Settled]:
    return settle_all(tmp_path_factory.mktemp("it"), READ_BY_HAND)


def _drafts(settled: dict[str, Settled]) -> dict[str, Json]:
    found = {task_id: draft(one.ruling, one.employee_id) for task_id, one in settled.items()}
    return {task_id: made.model_dump(mode="json") for task_id, made in found.items() if made}


def _replies(state: Path, drafts: dict[str, Json]) -> dict[str, tuple[int, Any]]:
    with running_mock(state) as mock:
        return {
            task_id: (status, body.get("comment"))
            for task_id, made in drafts.items()
            for status, body in [
                mock.call("POST", "/v1/confirmations", task_id, {"task_id": task_id, "draft": made})
            ]
        }


def test_requests_read_by_hand_are_the_labelled_it_requests() -> None:
    assert sorted(READ_BY_HAND) == sorted(i for i, label in LABELS.items() if label["workflow"] == "it")


# ---------- judge one: the labels ----------
@pytest.mark.parametrize("task_id", READ_BY_HAND)
def test_real_request_gives_the_labelled_action_and_facts(settled: dict[str, Settled], task_id: str) -> None:
    ruling, label = settled[task_id].ruling, LABELS[task_id]

    assert (ACTIONS[ruling.result], ruling.facts.model_dump()) == (label["action"], label["facts"])


@pytest.mark.parametrize("task_id", READ_BY_HAND)
def test_real_request_cites_the_labelled_records(settled: dict[str, Settled], task_id: str) -> None:
    # The policies and the employee's message are cited by the agent: the rules do not see them.
    labelled = {
        i for group in LABELS[task_id]["evidence_groups"] for i in group if i[:3] not in ("AQ-", "MSG")
    }

    assert set(settled[task_id].ruling.cites) == labelled


# ---------- judge two: the simulated employee ----------
def test_real_employee_accepts_every_draft(settled: dict[str, Settled], tmp_path: Path) -> None:
    replies = _replies(tmp_path / "fresh.sqlite", _drafts(settled))

    assert replies == {task_id: (201, None) for task_id in WRITES}


@pytest.mark.parametrize("field", OTHER)
def test_real_employee_declines_every_draft_with_one_field_changed(
    settled: dict[str, Settled], tmp_path: Path, field: str
) -> None:
    wrong = {
        task_id: {**made, field: OTHER[field] or SWAPPED[made[field]]}
        for task_id, made in _drafts(settled).items()
    }

    replies = _replies(tmp_path / "fresh.sqlite", wrong)

    assert ({status for status, _ in replies.values()}, len(replies)) == ({409}, 11)
