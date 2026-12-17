"""The real writer for the writer contract: the gateway, on the assessors' mock serving the stand-in's world.

The mock is given a dataset built from tests/write_boundary/world.py, so the same synthetic task, records
and faults are behind both parameters of the `service` fixture. The gateway is handed over as a task finds
it after its reads: the employee's requests and tickets listed, and the trip's options quoted.
"""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from pydantic import JsonValue

from core.contracts import WriteKind
from core.gateway.client import TaskGateway
from core.ports.service import ServiceRead, WriteReceipt
from tests.joined.mock import serving
from tests.write_boundary.standin import World
from tests.write_boundary.world import OTHER_EMPLOYEE, TRIP

_ITINERARY = (
    ("origin", TRIP["origin_city"]),
    ("destination", TRIP["destination_city"]),
    ("depart", TRIP["depart_date"]),
    ("return", TRIP["return_date"]),
)


def _dataset(world: World, task_id: str, employee_id: str) -> dict[str, Any]:
    """The stand-in's world in the shape tools/runtime.py loads. What no write route reads is left empty."""
    trip = "|".join(value for _, value in _ITINERARY)
    quotes: dict[str, list[dict[str, str]]] = {}
    for option_id, quoted_for in world.options.items():
        quotes.setdefault(f"{quoted_for}|{trip}", []).append(
            {"option_id": option_id, "employee_id": quoted_for}
        )
    unread = ("preferences", "clients", "projects", "assignments", "events", "notes", "messages", "cities")
    return {
        **{collection: {} for collection in unread},
        "name": "write-boundary-world",
        "as_of": "2031-03-07",
        "tasks": [{"task_id": task_id, "employee_id": employee_id}],
        "employees": {who: {"employee_id": who} for who in (employee_id, OTHER_EMPLOYEE)},
        "codes": {code: {"code": code} for code in sorted(world.codes)},
        "resources": {resource: {"resource_id": resource} for resource in sorted(world.resources)},
        "groups": {},
        "grants": {},
        "quotes": quotes,
        "travel_requests": world.travel_requests,
        "tickets": world.tickets,
        "answers": {},
        "policies": {},
        "sim": {task_id: {"answers": {}, "needed": [], "confirm": None, "decline": "", "restricted": []}},
        "reserved_ids": {},
        "faults": {"lost_ack": sorted(world.lost_ack), "quotes_unavailable": {}},
    }


class RealService:
    """A RecordWriter and a ServiceReader over one TaskGateway. `state` is the mock's own state file."""

    def __init__(self, url: str, state: Path, task_id: str, employee_id: str) -> None:
        self.state = state
        gateway = TaskGateway(url, task_id, employee_id)
        self._reader = gateway.client("submitter")
        self._writer = gateway.record_writer()
        self._reader.read(ServiceRead(route="/v1/travel/requests"))
        self._reader.read(ServiceRead(route="/v1/it/tickets"))
        gateway.client("travel").read(ServiceRead(route="/v1/travel/quotes", query=_ITINERARY))

    def read(self, call: ServiceRead) -> dict[str, JsonValue]:
        return self._reader.read(call)

    def post(self, kind: WriteKind, record_id: str | None, body: dict[str, JsonValue]) -> WriteReceipt:
        return self._writer.post(kind, record_id, body)


@contextmanager
def real_service(folder: Path, world: World, task_id: str, employee_id: str) -> Iterator[RealService]:
    data = folder / "data"
    data.mkdir()
    (data / "dataset.json").write_text(json.dumps(_dataset(world, task_id, employee_id)), encoding="utf-8")
    state = folder / "service.sqlite"
    with serving(state, data) as mock:
        yield RealService(mock.url, state, task_id, employee_id)
