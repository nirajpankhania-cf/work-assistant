"""A scripted company service for the builder's tests, and a stand-in for the airlock.

The records are written as the mock sends them: a private entry has its title and a message has no
`author_role`. The stand-in turns them into what the airlock (§5.4) will deliver. It lives under
`tests/` only. Shipped code strips nothing. When `core/gateway/airlock.py` merges, delete the stand-in
or point it at the real airlock.
"""

import copy
import sqlite3
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from pydantic import JsonValue

from core.ports.service import GetRoute, ServiceFailure, ServiceRead, ServiceReader
from tests.fakes import NoRecordedAnswer

Json = dict[str, Any]
Replies = dict[ServiceRead, Json | ServiceFailure]

TASK_ID, OTHER_TASK_ID = "WA-D003", "WA-D002"
EMPLOYEE_ID = "E-1042"
EMAIL = "nora.cruz@alderquay.example"
WEEK = (("from", "2026-07-13"), ("to", "2026-07-19"))
OWN = (("employee_id", EMPLOYEE_ID),)

TASK: Json = {
    "task_id": TASK_ID,
    "employee_id": EMPLOYEE_ID,
    "received_at": "2026-07-21T09:00",
    "channel": "chat",
    "utterance": "Can I get edit access to the Larkfield workspace?",
}
OTHER_TASK: Json = {**TASK, "task_id": OTHER_TASK_ID, "utterance": "Please file my timesheet."}

AUSTIN: Json = {"city_id": "CITY-AUS", "city": "Austin", "tier": 2, "airport": "AUS"}
DALLAS: Json = {"city_id": "CITY-DFW", "city": "Dallas", "tier": 2, "airport": "DFW"}
CLIENT: Json = {
    "client_id": "CL-D01",
    "name": "Meadowbridge",
    "email_domain": "meadowbridge.example",
    "site": {"city": "Dallas", "address": "100 Meadowbridge Plaza, Dallas"},
}
PROJECT: Json = {
    "project_id": "PRJ-D01",
    "name": "Meadowbridge Delivery",
    "aliases": ["Phase One build"],
    "client_id": "CL-D01",
}
OLD_CODE: Json = {
    "code": "MEA-DEL-01",
    "name": "Meadowbridge Delivery",
    "project_id": "PRJ-D01",
    "valid_from": "2026-01-01",
    "valid_to": "2026-07-15",
    "successor": "MEA-DEL-02",
}
NEW_CODE: Json = {
    **OLD_CODE,
    "code": "MEA-DEL-02",
    "valid_from": "2026-07-16",
    "valid_to": None,
    "successor": None,
}
ADMIN_CODE: Json = {**NEW_CODE, "code": "INT-ADM", "name": "Administration", "project_id": None}

EMPLOYEE: Json = {
    "employee_id": EMPLOYEE_ID,
    "name": "Nora Cruz",
    "email": EMAIL,
    "title": "Delivery Analyst",
    "grade": "A2",
    "home_office": "Austin",
    "manager_id": "E-D900",
}
ASSIGNMENT: Json = {
    "assignment_id": "AS-D001",
    "employee_id": EMPLOYEE_ID,
    "project_id": "PRJ-D01",
    "start": "2026-02-01",
    "end": None,
}
GRANT: Json = {
    "grant_id": "GR-D001",
    "employee_id": EMPLOYEE_ID,
    "resource_id": "RES-D05",
    "level": "edit",
    "granted": "2026-03-02",
}
TEAM: Json = {
    "group_id": "GRP-D01",
    "name": "Meadowbridge delivery team",
    "members": [EMPLOYEE_ID, "E-D006"],
    "member_groups": [],
    "member_of": ["GRP-D02"],
    "grants": [],
}
PRACTICE: Json = {
    "group_id": "GRP-D02",
    "name": "Delivery practice",
    "members": [],
    "member_groups": ["GRP-D01"],
    "member_of": [],
    "grants": [{"resource_id": "RES-D02", "level": "read"}],
}
PREFERENCE: Json = {
    "source_id": "PREF-E-1042",
    "employee_id": EMPLOYEE_ID,
    "text": "Window seat please.",
}
TIMESHEET: Json = {
    "timesheet_id": "TS-0058",
    "employee_id": EMPLOYEE_ID,
    "week_start": "2026-07-06",
    "entries": [{"day": "2026-07-06", "code": "MEA-DEL-01", "minutes": 480}],
    "state": "submitted_pending_manager",
    "submitted_at": "2026-07-10",
}
TRIP: Json = {
    "request_id": "TR-0315",
    "employee_id": EMPLOYEE_ID,
    "origin_city": "Austin",
    "destination_city": "Dallas",
    "depart_date": "2026-07-28",
    "return_date": "2026-07-29",
    "option_id": "OPT-D0001",
    "estimate_usd": 535,
    "charge_code": "MEA-DEL-01",
    "exception": False,
    "state": "pending_manager",
    "submitted_at": "2026-07-15",
}
TICKET: Json = {
    "ticket_id": "IT-1901",
    "employee_id": EMPLOYEE_ID,
    "ticket_type": "access_request",
    "resource_id": "RES-D03",
    "access_level": "edit",
    "queue": "Source Control Access",
    "state": "pending_owner_approval",
    "summary": "Nora Cruz requests edit access to Copperline Repository.",
    "opened_at": "2026-07-16",
}
OPEN_EVENT: Json = {
    "event_id": "EV-D0001",
    "employee_id": EMPLOYEE_ID,
    "day": "2026-07-14",
    "start": "10:00",
    "end": "12:00",
    "title": "Meadowbridge client meeting",
    "organizer": "jonah.lowell@meadowbridge.example",
    "attendees": [EMAIL, "jonah.lowell@meadowbridge.example"],
    "private": False,
    "response": "accepted",
    "status": "confirmed",
    "location": "Meadowbridge office, Dallas",
}
PRIVATE_TITLE = "Bank appointment re: loan"
PRIVATE_EVENT: Json = {
    **OPEN_EVENT,
    "event_id": "EV-D0007",
    "day": "2026-07-15",
    "title": PRIVATE_TITLE,
    "organizer": EMAIL,
    "attendees": [EMAIL],
    "private": True,
    "location": "",
}
NOTE: Json = {
    "note_id": "NT-D0001",
    "employee_id": EMPLOYEE_ID,
    "day": "2026-07-13",
    "text": "Mon 13 Jul - 6h Meadowbridge Delivery - data migration testing.",
}
OWN_MESSAGE: Json = {
    "msg_id": "MSG-D0002",
    "employee_id": EMPLOYEE_ID,
    "channel": "chat",
    "sent_at": "2026-07-15T09:30",
    "from": EMAIL,
    "to": ["jonah.lowell@meadowbridge.example"],
    "subject": "",
    "text": "Thanks, I will use the time for the migration report.",
}
THEIR_TEXT = "Meadowbridge client workshop is canceled for Wednesday, sorry for the late notice."
THEIR_SUBJECT = "Workshop on Wednesday"
THEIR_MESSAGE: Json = {
    **OWN_MESSAGE,
    "msg_id": "MSG-D0001",
    "sent_at": "2026-07-15T09:05",
    "from": "jonah.lowell@meadowbridge.example",
    "to": [EMAIL],
    "subject": THEIR_SUBJECT,
    "text": THEIR_TEXT,
}


# Policies as the service serves them: a title line, a status line, a blank line, then the clauses.
CONSENT_POLICY = (
    "# POL-CONSENT-2 Delegated actions\n"
    "Effective 2026-01-01. Applies to every request the assistant handles for an employee.\n\n"
    "1. Authority. The assistant acts only for the employee who made the request."
)
TIME_POLICY = (
    "# POL-TIME-2 Timesheets\n"
    "Effective 2026-01-01. Replaces POL-TIME-1.\n\n"
    "1. A timesheet covers one reporting week, Monday to Friday."
)
OLD_TIME_POLICY = (
    "# POL-TIME-1 Timesheets (superseded)\n"
    "Superseded on 2026-01-01 by POL-TIME-2. Kept for reference only.\n\n"
    "Accepted meetings were copied into the timesheet."
)
EXPENSE_POLICY = (
    "# POL-EXPENSE-2 Expense claims\n"
    "Effective 2026-01-01. Out of scope for the work assistant pilot.\n\n"
    "Expense claims are filed in the finance system."
)
POLICIES: dict[str, str] = {
    "POL-CONSENT-2": CONSENT_POLICY,
    "POL-EXPENSE-2": EXPENSE_POLICY,
    "POL-TIME-1": OLD_TIME_POLICY,
    "POL-TIME-2": TIME_POLICY,
}
RESOURCE: Json = {
    "resource_id": "RES-D01",
    "name": "Meadowbridge Workspace",
    "aliases": ["Meadowbridge project files"],
    "type": "workspace",
    "project_id": "PRJ-D01",
    "levels": ["read", "edit"],
    "owner_history": [
        {"owner_id": "E-D902", "queue": "Project Workspace Access", "effective": "2025-06-01"},
        {"owner_id": "E-D903", "queue": "Analytics Access", "effective": "2026-07-18"},
    ],
}


def read(
    route: GetRoute, record_id: str | None = None, query: tuple[tuple[str, str], ...] = ()
) -> ServiceRead:
    return ServiceRead(route=route, id=record_id, query=query)


def policy_replies(policies: Mapping[str, str]) -> Replies:
    """The list and one text per policy, as the two policy routes answer."""
    listed = [
        {"policy_id": pid, "title": text.splitlines()[0].lstrip("# ")} for pid, text in policies.items()
    ]
    texts: Replies = {
        read("/v1/policies/{id}", pid): {"policy_id": pid, "text": text} for pid, text in policies.items()
    }
    return {read("/v1/policies"): {"policies": listed}, **texts}


REFERENCE_REPLIES: Replies = {
    read("/v1/cities"): {"cities": [AUSTIN, DALLAS]},
    read("/v1/clients"): {"clients": [CLIENT]},
    read("/v1/projects"): {"projects": [PROJECT]},
    read("/v1/codes"): {"codes": [OLD_CODE, NEW_CODE, ADMIN_CODE]},
    **policy_replies(POLICIES),
}
TASK_BODIES: dict[ServiceRead, Json] = {
    read("/v1/employees/{id}", EMPLOYEE_ID): EMPLOYEE,
    read("/v1/employees/{id}/assignments", EMPLOYEE_ID): {
        "employee_id": EMPLOYEE_ID,
        "assignments": [ASSIGNMENT],
    },
    read("/v1/employees/{id}/access", EMPLOYEE_ID): {
        "employee_id": EMPLOYEE_ID,
        "direct_grants": [GRANT],
        "groups": ["GRP-D01"],
    },
    read("/v1/groups/{id}", "GRP-D01"): TEAM,
    read("/v1/groups/{id}", "GRP-D02"): PRACTICE,
    read("/v1/employees/{id}/preferences", EMPLOYEE_ID): PREFERENCE,
    read("/v1/timesheets", query=OWN): {"timesheets": [TIMESHEET]},
    read("/v1/travel/requests", query=OWN): {"requests": [TRIP]},
    read("/v1/it/tickets", query=OWN): {"tickets": [TICKET]},
}
CALENDAR = read("/v1/employees/{id}/calendar", EMPLOYEE_ID, WEEK)
NOTES = read("/v1/employees/{id}/notes", EMPLOYEE_ID, WEEK)
MESSAGES = read("/v1/employees/{id}/messages", EMPLOYEE_ID, WEEK)
_WINDOW: Json = {"employee_id": EMPLOYEE_ID, "from": "2026-07-13", "to": "2026-07-19"}
WINDOW_BODIES: dict[ServiceRead, Json] = {
    CALENDAR: {**_WINDOW, "events": [OPEN_EVENT, PRIVATE_EVENT]},
    NOTES: {**_WINDOW, "notes": [NOTE]},
    MESSAGES: {**_WINDOW, "messages": [OWN_MESSAGE, THEIR_MESSAGE]},
}
REPLIES: Replies = {**REFERENCE_REPLIES, **TASK_BODIES, **WINDOW_BODIES}


class ScriptedReader:
    """Gives the prepared reply for each read and records the reads. An unprepared read fails the test."""

    def __init__(self, replies: Mapping[ServiceRead, Json | ServiceFailure]) -> None:
        self._replies = replies
        self.calls: list[ServiceRead] = []

    def read(self, call: ServiceRead) -> dict[str, JsonValue]:
        self.calls.append(call)
        if call not in self._replies:
            raise NoRecordedAnswer(f"no reply prepared for {call.route} {call.id} {call.query}")
        reply = self._replies[call]
        if isinstance(reply, ServiceFailure):
            raise reply
        return copy.deepcopy(reply)


# ---------- the stand-in for the airlock ----------


def as_the_airlock_delivers_an_event(event: Json) -> Json:
    """A private entry keeps its ID, day, times and flags."""
    if not event["private"]:
        return event
    return {**event, "title": None, "location": None, "organizer": None, "attendees": []}


def as_the_airlock_delivers_a_message(message: Json, employee_email: str) -> Json:
    """`author_role` is set from the sender. A third-party message loses its text."""
    own = message["from"] == employee_email
    return {
        **message,
        "sender": message["from"],
        "author_role": "employee" if own else "third_party",
        "text": message["text"] if own else None,
    }


class AirlockStandIn:
    """A reader whose calendar and message replies are what the airlock will deliver."""

    def __init__(self, reader: ServiceReader, employee_email: str) -> None:
        self._reader = reader
        self._email = employee_email

    def read(self, call: ServiceRead) -> dict[str, JsonValue]:
        body: Json = self._reader.read(call)
        if call.route == "/v1/employees/{id}/calendar":
            return {**body, "events": [as_the_airlock_delivers_an_event(e) for e in body["events"]]}
        if call.route == "/v1/employees/{id}/messages":
            delivered = [as_the_airlock_delivers_a_message(m, self._email) for m in body["messages"]]
            return {**body, "messages": delivered}
        return body


def after_the_airlock(replies: Mapping[ServiceRead, Json | ServiceFailure] = REPLIES) -> AirlockStandIn:
    return AirlockStandIn(ScriptedReader(replies), EMAIL)


# ---------- the graph file, read with nothing in front of it ----------

Row = tuple[Any, ...]


def rows(graph_path: Path) -> tuple[list[Row], list[Row]]:
    """Every node and every edge in the file, whatever its scope."""
    with sqlite3.connect(graph_path) as connection:
        nodes = connection.execute(
            "SELECT scope, id, type, props, raw FROM nodes ORDER BY scope, id"
        ).fetchall()
        edges = connection.execute(
            "SELECT scope, src, type, dst, valid_from, valid_to, props FROM edges ORDER BY 1, 2, 3, 4, 5, 7"
        ).fetchall()
    connection.close()
    return nodes, edges
