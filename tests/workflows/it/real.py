"""The IT rules run on development requests, through the real mock, gateway and graph store."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, time
from pathlib import Path
from typing import Any

from core import contracts as c
from core.gateway.client import TaskGateway, read_queue
from core.graph.build import GraphBuilder, Loaded, Reference
from core.graph.sqlite_store import SqliteGraphStore
from core.ports.graph_store import EffectiveAccess, OpenTicket, OwnerQueue
from core.ports.service import ServiceRead
from tests.contracts.support import WORLD, Json, running_mock
from workflows.it.rules import Case, Ruling, settle

Reading = tuple[str, Any, c.History]  # the resource words, the level and the history
POLICY = c.PolicyParams(
    limit_usd_by_tier=(),
    same_day_departure_from=time(12),
    same_day_return_until=time(16),
    arrival_buffer_minutes=0,
    departure_buffer_minutes=0,
    service_desk_queue="Service Desk - Access Issues",  # AQ-IT-ACCESS-2026, clause 4
)
ACTIONS = {
    "update_ticket": "update_existing",
    "access_request": "submit",
    "incident": "submit",
    "nothing_to_do": "no_action",
    "ask": "clarify",
    "clarify": "clarify",
}


@dataclass
class Settled:
    employee_id: str
    ruling: Ruling


def _settle(
    gateway: TaskGateway, store: SqliteGraphStore, task: Json, reference: Reference, reading: Reading
) -> Settled:
    task_id, employee_id = task["task_id"], task["employee_id"]
    mention, needed, history = reading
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


def settle_all(folder: Path, readings: Mapping[str, Reading]) -> dict[str, Settled]:
    """What the rules decide for each task, given how its request was read."""
    store = SqliteGraphStore(folder / "graph.sqlite")
    try:
        with running_mock(folder / "fresh.sqlite") as mock:
            tasks = [task for task in read_queue(mock.url)["tasks"] if task["task_id"] in readings]
            first = TaskGateway(mock.url, tasks[0]["task_id"], tasks[0]["employee_id"])
            reference = GraphBuilder(
                first.client("evidence"),
                store,
                tasks[0]["task_id"],
                tasks[0]["employee_id"],
                policy_reader=first.client("router"),
            ).load_reference(on=date.fromisoformat(WORLD["as_of"]))
            assert isinstance(reference, Reference)
            return {
                task["task_id"]: _settle(
                    TaskGateway(mock.url, task["task_id"], task["employee_id"]),
                    store,
                    task,
                    reference,
                    readings[task["task_id"]],
                )
                for task in tasks
            }
    finally:
        store.close()
