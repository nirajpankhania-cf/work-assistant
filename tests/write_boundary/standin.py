"""A stand-in for the service's write routes and listings, for tests only.

It is both a RecordWriter and a ServiceReader, bound to one task and one employee. It keeps its records in a
file with the service's own state schema (`runtime.connect`), and it uses the service's own `material`,
`canonical` and `digest`, so a write is checked, saved and listed as `write()` and `all_records()` do it in
tools/runtime.py. Every count is in the file, so it survives a killed process.
"""

import importlib.util
import json
import sqlite3
from collections.abc import Iterator, Mapping
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from types import ModuleType
from typing import Any

from pydantic import JsonValue

from core.contracts import WriteKind
from core.ports.service import AcknowledgmentLost, ServiceFailure, ServiceRead, WriteReceipt
from tests.write_boundary.world import CODES, OPTIONS, RESOURCES, SEED_REQUESTS, SEED_TICKETS, TRIP

ROOT = Path(__file__).resolve().parents[2]
# The service writes its clock here. A fixed value keeps the tests repeatable.
AT = "2031-03-07T09:00:00.000+00:00"


def _runtime() -> ModuleType:
    spec = importlib.util.spec_from_file_location("service_runtime_for_writes", ROOT / "tools" / "runtime.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


runtime = _runtime()


@dataclass(frozen=True)
class World:
    codes: frozenset[str]
    options: Mapping[str, str]  # option ID -> the employee it was quoted for
    resources: frozenset[str]
    travel_requests: Mapping[str, Mapping[str, Any]]
    tickets: Mapping[str, Mapping[str, Any]]
    lost_ack: frozenset[str]  # tasks whose first write is saved and then answered with a 504
    dropped: frozenset[str]  # test-only: tasks whose first post is lost before anything is saved


def world(lost_ack: frozenset[str] = frozenset(), dropped: frozenset[str] = frozenset()) -> World:
    return World(CODES, OPTIONS, RESOURCES, SEED_REQUESTS, SEED_TICKETS, lost_ack, dropped)


# The system each write kind is in, and the service's own name for the kind of write.
_KINDS: dict[WriteKind, tuple[str, str]] = {
    "timesheet_create": ("timesheet", "create"),
    "travel_create": ("travel", "create"),
    "travel_amend": ("travel", "amend"),
    "ticket_create": ("it", "create"),
    "ticket_comment": ("it", "comment"),
}
COPIED_FROM_THE_TICKET = ("employee_id", "ticket_type", "resource_id", "access_level", "queue")
# The listing route, the system it lists and the key of its list.
_LISTINGS = {
    "/v1/timesheets": ("timesheet", "timesheets"),
    "/v1/travel/requests": ("travel", "requests"),
    "/v1/it/tickets": ("it", "tickets"),
}


# The one itinerary the world has fares for, as the quotes route takes it in its query.
_QUOTED_TRIP = {
    "origin": TRIP["origin_city"],
    "destination": TRIP["destination_city"],
    "depart": TRIP["depart_date"],
    "return": TRIP["return_date"],
}
_RECORD_ID_FIELDS = ("timesheet_id", "request_id", "ticket_id", "option_id")


@contextmanager
def _db(path: Path) -> Iterator[sqlite3.Connection]:
    """One transaction, committed on success, and the connection closed."""
    with closing(runtime.connect(path)) as db, db:
        yield db


def saved_writes(state: Path) -> list[dict[str, Any]]:
    """The service's `writes` table, as tools/evaluate.py reads it."""
    with _db(state) as db:
        return [dict(row) for row in db.execute("SELECT * FROM writes ORDER BY seq")]


class StandIn:
    def __init__(self, state: Path, world: World, task_id: str, employee_id: str) -> None:
        self.state, self.world = state, world
        self.task_id, self.employee_id = task_id, employee_id

    def _all_records(self, system: str, employee_id: str) -> list[dict[str, Any]]:
        base = {"travel": self.world.travel_requests, "it": self.world.tickets, "timesheet": {}}[system]
        out = {key: dict(value) for key, value in base.items() if value["employee_id"] == employee_id}
        with _db(self.state) as db:
            for row in db.execute("SELECT record_id, body FROM records WHERE system=?", (system,)):
                body = json.loads(row["body"])
                if body["employee_id"] == employee_id:
                    out[row["record_id"]] = body
        return [out[key] for key in sorted(out)]

    def _options(self) -> list[JsonValue]:
        """The options quoted for the task's employee, as rows that name their owner."""
        return [
            {"option_id": option_id, "employee_id": employee}
            for option_id, employee in sorted(self.world.options.items())
            if employee == self.employee_id
        ]

    def read(self, call: ServiceRead) -> dict[str, JsonValue]:
        if call.route == "/v1/travel/requests/{id}/requote":
            request = self._stored("travel", str(call.id))
            if not request or request["employee_id"] != self.employee_id:
                raise ServiceFailure("refused")
            return {"request_id": call.id, "options": self._options()}
        # The service answers 403 for an employee the task was not raised by.
        if dict(call.query).get("employee_id") != self.employee_id:
            raise ServiceFailure("refused")
        if call.route == "/v1/travel/quotes":
            # The service keys its quotes by the itinerary. Any other trip has no fares.
            asked = {name: value for name, value in call.query if name != "employee_id"}
            return {"options": self._options() if asked == _QUOTED_TRIP else []}
        system, key = _LISTINGS[call.route]
        # Through JSON, as a body arrives over HTTP.
        listing: dict[str, JsonValue] = json.loads(
            json.dumps({key: self._all_records(system, self.employee_id)})
        )
        return listing

    def confirm(self, draft: Mapping[str, Any]) -> tuple[str, str]:
        """The service's confirmation of a draft the employee accepts: its ID and the hash it gives."""
        found = runtime.material(dict(draft))
        with _db(self.state) as db:
            confirmation_id = f"CNF-{runtime.bump(db, 'confirmation_ids'):05d}"
            db.execute(
                "INSERT INTO confirmations(id,at,task_id,material,material_hash) VALUES(?,?,?,?,?)",
                (confirmation_id, AT, self.task_id, runtime.canonical(found), runtime.digest(found)),
            )
        return confirmation_id, str(runtime.digest(found))

    def confirmations(self) -> dict[str, tuple[str, str]]:
        """Confirmation ID -> (task, hash), as tools/evaluate.py reads them."""
        with _db(self.state) as db:
            rows = db.execute("SELECT id, task_id, material_hash FROM confirmations").fetchall()
        return {row["id"]: (row["task_id"], row["material_hash"]) for row in rows}

    def save(self, system: str, record: Mapping[str, Any]) -> None:
        """Changes a record as someone else would, for a test's arrangement."""
        record_id = record[{"timesheet": "timesheet_id", "travel": "request_id", "it": "ticket_id"}[system]]
        with _db(self.state) as db:
            db.execute(
                "INSERT OR REPLACE INTO records(record_id,system,body) VALUES(?,?,?)",
                (record_id, system, runtime.canonical(dict(record))),
            )

    def posts(self) -> int:
        """Every post call made on this file, by any task."""
        with _db(self.state) as db:
            count: int = runtime.peek(db, "posts")
            return count

    def _stored(self, system: str, record_id: str) -> dict[str, Any] | None:
        with _db(self.state) as db:
            row = db.execute("SELECT body FROM records WHERE record_id=?", (record_id,)).fetchone()
        if row:
            found: dict[str, Any] = json.loads(row["body"])
            return found
        seed = {"travel": self.world.travel_requests, "it": self.world.tickets}[system].get(record_id)
        return dict(seed) if seed else None

    def _checked(self, kind: WriteKind, record_id: str | None, body: Mapping[str, Any]) -> dict[str, Any]:
        """The material the service hashes, after its checks, in its order. Raises ValueError, or
        ServiceFailure("refused") when the record in the path is not stored: the real writer never sends
        a change to a record the employee's listing did not produce, so the service's 404 is not seen."""
        employee = self.employee_id
        if kind == "timesheet_create":
            found = runtime.material({**body, "workflow": "timesheet"})
            week = found["week_start"]
            if date.fromisoformat(week).weekday() != 0:
                raise ValueError("week_start must be a Monday")
            for entry in found["entries"]:
                if entry["code"] not in self.world.codes:
                    raise ValueError("unknown charge code")
                if not (
                    week <= entry["day"] <= str(date.fromordinal(date.fromisoformat(week).toordinal() + 6))
                ):
                    raise ValueError("entry day is outside the week")
        elif kind == "travel_create":
            found = runtime.material({**body, "workflow": "travel", "request_id": ""})
            if self.world.options.get(found["option_id"]) != employee:
                raise ValueError("unknown option for this employee")
            if found["charge_code"] not in self.world.codes:
                raise ValueError("unknown charge code")
        elif kind == "travel_amend":
            request = self._stored("travel", str(record_id))
            if not request:
                raise ServiceFailure("refused")  # as the gateway does, before the network (D-39)
            found = runtime.material(
                {
                    **body,
                    "workflow": "travel",
                    "request_id": record_id,
                    "employee_id": request["employee_id"],
                    "charge_code": body.get("charge_code", request["charge_code"]),
                }
            )
            if found["option_id"] not in self.world.options:
                raise ValueError("unknown option")
        elif kind == "ticket_create":
            found = runtime.material({**body, "workflow": "it", "existing_ticket": ""})
            if found["resource_id"] not in self.world.resources:
                raise ValueError("unknown resource")
            if found["ticket_type"] not in ("access_request", "incident"):
                raise ValueError("ticket_type must be access_request or incident")
            if found["access_level"] not in ("read", "edit"):
                raise ValueError("access_level must be read or edit")
        else:
            ticket = self._stored("it", str(record_id))
            if not ticket:
                raise ServiceFailure("refused")  # as the gateway does, before the network (D-39)
            if not isinstance(body.get("text"), str) or not str(body["text"]).strip():
                raise ValueError("text is required")
            found = runtime.material(
                {
                    "workflow": "it",
                    **{name: ticket[name] for name in COPIED_FROM_THE_TICKET},
                    "existing_ticket": record_id,
                }
            )
        if found["employee_id"] != employee:
            raise ValueError("employee_id does not match the task's employee")
        return dict(found)

    def post(self, kind: WriteKind, record_id: str | None, body: dict[str, JsonValue]) -> WriteReceipt:
        # Counted in its own transaction first, so a killed process still counts the call.
        with _db(self.state) as db:
            first_post = runtime.bump(db, f"posts:{self.task_id}") == 1
            runtime.bump(db, "posts")
        if first_post and self.task_id in self.world.dropped:
            raise AcknowledgmentLost
        try:
            found = self._checked(kind, record_id, body)
        except ValueError:
            raise ServiceFailure("refused") from None
        system, write_kind = _KINDS[kind]
        with _db(self.state) as db:
            first = runtime.peek(db, f"writes:{self.task_id}") == 0
            runtime.bump(db, f"writes:{self.task_id}")
            if write_kind == "create":
                rid = f"{runtime.PREFIX[system]}-9{runtime.bump(db, 'overflow:' + system):03d}"
                record = self._created(system, rid, found, body)
            else:
                rid = str(record_id)
                record = self._changed(write_kind, self._stored(system, rid) or {}, found, body)
            db.execute(
                "INSERT OR REPLACE INTO records(record_id,system,body) VALUES(?,?,?)",
                (rid, system, runtime.canonical(record)),
            )
            db.execute(
                "INSERT INTO record_versions(record_id,body) VALUES(?,?)", (rid, runtime.canonical(record))
            )
            db.execute(
                "INSERT INTO writes(at,task_id,client,system,kind,record_id,payload,material,material_hash,"
                "confirmation_id) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    AT,
                    self.task_id,
                    "",
                    system,
                    write_kind,
                    rid,
                    runtime.canonical(body),
                    runtime.canonical(found),
                    runtime.digest(found),
                    str(body.get("confirmation_id") or ""),
                ),
            )
        if first and self.task_id in self.world.lost_ack:
            raise AcknowledgmentLost
        return WriteReceipt(record_id=rid, state=record["state"])

    def _changed(
        self, write_kind: str, stored: dict[str, Any], found: dict[str, Any], body: Mapping[str, Any]
    ) -> dict[str, Any]:
        if write_kind == "comment":
            return {**stored, "updates": [*stored.get("updates", []), {"text": body["text"], "at": AT}]}
        return {
            **stored,
            "option_id": found["option_id"],
            "estimate_usd": found["estimate_usd"],
            "charge_code": found["charge_code"],
            "exception": found["exception"],
            "justification": str(body.get("justification", "")),
            "state": "pending_exception_approval" if found["exception"] else "pending_manager",
            "amended_at": AT,
        }

    def _created(
        self, system: str, rid: str, found: dict[str, Any], body: Mapping[str, Any]
    ) -> dict[str, Any]:
        employee = self.employee_id
        if system == "timesheet":
            return {
                "timesheet_id": rid,
                "employee_id": employee,
                "week_start": found["week_start"],
                "entries": found["entries"],
                "state": "submitted_pending_manager",
                "submitted_at": AT,
            }
        if system == "travel":
            return {
                "request_id": rid,
                "employee_id": employee,
                "origin_city": body.get("origin_city", ""),
                "destination_city": body.get("destination_city", ""),
                "depart_date": body.get("depart_date", ""),
                "return_date": body.get("return_date", ""),
                "option_id": found["option_id"],
                "estimate_usd": found["estimate_usd"],
                "charge_code": found["charge_code"],
                "exception": found["exception"],
                "justification": str(body.get("justification", "")),
                "state": "pending_exception_approval" if found["exception"] else "pending_manager",
                "submitted_at": AT,
            }
        return {
            "ticket_id": rid,
            "employee_id": employee,
            "ticket_type": found["ticket_type"],
            "resource_id": found["resource_id"],
            "access_level": found["access_level"],
            "queue": found["queue"],
            "summary": str(body.get("summary", "")),
            "state": "pending_owner_approval"
            if found["ticket_type"] == "access_request"
            else "open_service_desk",
            "opened_at": AT,
        }


class NewProcess:
    """The gateway's rule in front of the stand-in (D-39): a write may name only an option and a record
    that a read through this same object has listed under the task's employee. A new one has listed
    nothing, as the gateway of a process that has just started. `reads` keeps every call it was asked for."""

    def __init__(self, service: StandIn) -> None:
        self.service = service
        self.listed: set[str] = set()
        self.reads: list[ServiceRead] = []

    def read(self, call: ServiceRead) -> dict[str, JsonValue]:
        self.reads.append(call)
        if call.id is not None and call.id not in self.listed:
            raise ServiceFailure("refused")
        body = self.service.read(call)
        rows = [row for found in body.values() if isinstance(found, list) for row in found]
        for row in rows:
            if isinstance(row, dict) and row.get("employee_id") == self.service.employee_id:
                self.listed |= {str(row[name]) for name in _RECORD_ID_FIELDS if name in row}
        return body

    def post(self, kind: WriteKind, record_id: str | None, body: dict[str, JsonValue]) -> WriteReceipt:
        named = [record_id, body.get("option_id")]
        if any(name is not None and name not in self.listed for name in named):
            raise ServiceFailure("refused")  # before the network: the stand-in never sees the call
        return self.service.post(kind, record_id, body)
