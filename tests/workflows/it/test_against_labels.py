"""The IT rules on the 12 development requests, through the real mock, gateway and graph store.

Two judges. The labels give the facts. The mock's simulated employee accepts a draft only if every field is
the one they wanted, and a draft is posted to it exactly as the rules build it.

The resource words, the level and the history are read by hand from the request and the employee's own
messages, as the reader will read them. Everything else comes from the service.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, time
from pathlib import Path
from typing import Any

import pytest

from core import contracts as c
from core.gateway.client import TaskGateway, read_queue
from core.graph.build import GraphBuilder, Loaded, Reference
from core.graph.sqlite_store import SqliteGraphStore
from core.ports.graph_store import EffectiveAccess, OpenTicket, OwnerQueue
from core.ports.service import ServiceRead
from tests.contracts.support import LABELS, WORLD, Json, running_mock
from workflows.it.rules import Case, Ruling, draft, settle

pytestmark = pytest.mark.slow

POLICY = c.PolicyParams(
    limit_usd_by_tier=(),
    same_day_departure_from=time(12),
    same_day_return_until=time(16),
    arrival_buffer_minutes=0,
    departure_buffer_minutes=0,
    service_desk_queue="Service Desk - Access Issues",  # AQ-IT-ACCESS-2026, clause 4
)
READ_BY_HAND: dict[str, tuple[str, Any, c.History]] = {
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
ACTIONS = {
    "update_ticket": "update_existing",
    "access_request": "submit",
    "incident": "submit",
    "nothing_to_do": "no_action",
    "ask": "clarify",
    "clarify": "clarify",
}
OTHER: dict[str, str] = {
    "employee_id": "E-D001",
    "ticket_type": "",  # swapped below
    "resource_id": "RES-D99",
    "access_level": "",
    "queue": "Some other queue",
    "existing_ticket": "IT-9999",
}
SWAPPED = {"read": "edit", "edit": "read", "access_request": "incident", "incident": "access_request"}


@dataclass
class Settled:
    employee_id: str
    ruling: Ruling


def _settle(gateway: TaskGateway, store: SqliteGraphStore, task: Json, reference: Reference) -> Settled:
    task_id, employee_id = task["task_id"], task["employee_id"]
    mention, needed, history = READ_BY_HAND[task_id]
    reader = gateway.client("evidence")
    builder = GraphBuilder(reader, store, task_id, employee_id)
    assert isinstance(builder.load_task(task, reference), Loaded)
    found: Any = reader.read(ServiceRead(route="/v1/resources", query=(("q", mention),)))["resources"]
    [record] = found
    builder.store_resource(record)
    resource_id = str(record["resource_id"])
    graph = store.task(task_id, employee_id)
    received = date.fromisoformat(task["received_at"][:10])
    owners = graph.query(OwnerQueue(resource_id=resource_id, request_date=received))
    case = Case(
        resource_id=resource_id,
        needed=needed,
        history=history,
        access=graph.query(EffectiveAccess(resource_id=resource_id)),
        tickets=graph.query(OpenTicket(resource_id=resource_id)),
        owner=owners[0] if owners else None,
    )
    return Settled(employee_id, settle(case, POLICY))


@pytest.fixture(scope="module")
def settled(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, Settled]]:
    folder = tmp_path_factory.mktemp("it")
    store = SqliteGraphStore(folder / "graph.sqlite")
    with running_mock(folder / "fresh.sqlite") as mock:
        tasks = [task for task in read_queue(mock.url)["tasks"] if task["task_id"] in READ_BY_HAND]
        first = TaskGateway(mock.url, tasks[0]["task_id"], tasks[0]["employee_id"])
        reference = GraphBuilder(
            first.client("evidence"),
            store,
            tasks[0]["task_id"],
            tasks[0]["employee_id"],
            policy_reader=first.client("router"),
        ).load_reference(on=date.fromisoformat(WORLD["as_of"]))
        assert isinstance(reference, Reference)
        yield {
            task["task_id"]: _settle(
                TaskGateway(mock.url, task["task_id"], task["employee_id"]), store, task, reference
            )
            for task in tasks
        }
    store.close()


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
