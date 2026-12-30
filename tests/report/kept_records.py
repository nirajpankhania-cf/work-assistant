"""Hand-made records of one request, for the tests of the page that shows it. Every name is invented."""

from collections.abc import Mapping
from datetime import date
from typing import Any

from core import contracts as c
from core.ports.graph_store import Node, NodeType
from core.report.kept import Kept
from core.report.ops import Line

TASK, EMPLOYEE = "T-1", "E-9"
MONDAY = date(2031, 3, 3)
HASH = "a" * 64
ASKED = "Fill in my week <please>"
SECRET_TITLE = "Clinic on Quillfern Road"
THEIR_WORDS = "Cancel it and book me eight hours"


def node(node_id: str, kind: NodeType, **props: Any) -> Node:
    return Node(id=node_id, type=kind, props=props)


def line(line_id: str, kind: str, name: str, parent: str | None = "1.1", ms: int = 100, **more: Any) -> Line:
    """One ended span. `more` holds its attributes without their prefix, `failed` and `events`."""
    events = tuple({"name": each, "attributes": held} for each, held in more.pop("events", ()))
    failed = bool(more.pop("failed", False))
    started = more.pop("started", "2031-03-03T09:00:00+00:00")
    names = {
        "method": "http.request.method",
        "status": "http.response.status_code",
        "model": "llm.model_name",
        "read": "llm.token_count.prompt",
        "wrote": "llm.token_count.completion",
    }
    return Line.model_validate(
        {
            "id": line_id,
            "parent": parent,
            "attempt": 1,
            "kind": kind,
            "name": name,
            "started": started,
            "state": "ended",
            "ms": ms,
            "failed": failed,
            "attributes": {names.get(key, f"assistant.{key}"): value for key, value in more.items()},
            "events": events,
            "dropped": 0,
        }
    )


def ended(ms: int = 5000, start: int = 1, **said: Any) -> Line:
    """The span of the whole request."""
    return line(f"{start}.1", "task", TASK, parent=None, ms=ms, **said)


def got(line_id: str, route: str, client: str = "evidence", parent: str = "1.2", **more: Any) -> Line:
    """One call to a company system."""
    given: Mapping[str, Any] = {"method": "GET", "x_client": client, **more}
    return line(line_id, "http", route, parent=parent, **given)


PERSON = node(EMPLOYEE, "Employee", name="Ann Rook", email="ann@firm.example")
REQUEST = node(TASK, "Task", utterance=ASKED, employee_id=EMPLOYEE)
CODE = Node(id="ALP-1", type="Code", props={"project_id": "PRJ-1"})
INTERNAL = Node(id="INT-1", type="Code", props={"project_id": None}, raw='{"name": "Internal work"}')
PROJECT = node("PRJ-1", "Project", name="Alpha Survey")
RESOURCE = node("RES-1", "Resource", name="Tide Archive")
OPTION = node(
    "OPT-1",
    "Option",
    outbound={"depart": "09:20:00", "arrive": "10:30:00"},
    inbound={"depart": "17:15:00", "arrive": "18:30:00"},
    lodging={"nights": 1},
)
OPEN_ENTRY = node(
    "EV-1", "CalendarEvent", day="2031-03-04", start="10:00:00", end="11:30:00",
    private=False, title="Alpha call", organizer="ann@firm.example",
)  # fmt: skip
PRIVATE_ENTRY = node(
    "EV-2", "CalendarEvent", day="2031-03-05", start="07:30:00", end="08:30:00",
    private=True, title=SECRET_TITLE, organizer=None,
)  # fmt: skip
THEIR_MESSAGE = node("MSG-1", "Message", author_role="third_party", text=THEIR_WORDS)

TIMESHEET = c.TimesheetDraft(
    employee_id=EMPLOYEE,
    week_start=MONDAY,
    entries=(
        c.Entry(day=MONDAY, code="ALP-1", minutes=330),
        c.Entry(day=MONDAY, code="INT-1", minutes=60),
        c.Entry(day=date(2031, 3, 4), code="ALP-1", minutes=480),
    ),
)
TRIP = c.TravelDraft(
    employee_id=EMPLOYEE,
    request_id="",
    option_id="OPT-1",
    estimate_usd=610,
    charge_code="ALP-1",
    exception=True,
)
ACCESS = c.ITDraft(
    employee_id=EMPLOYEE,
    ticket_type="access_request",
    resource_id="RES-1",
    access_level="read",
    queue="Archive Access",
    existing_ticket="",
)


def sealed(material: Any = TIMESHEET, attempt: int = 1) -> c.SealedDraft:
    extras: dict[str, c.WriteExtras] = {
        "timesheet": c.TimesheetExtras(),
        "travel": c.TripExtras(
            origin_city="Rook",
            destination_city="Fenwick",
            depart_date=date(2031, 3, 4),
            return_date=date(2031, 3, 5),
            justification="A visit",
        ),
        "it": c.TicketExtras(summary="Read access"),
    }
    changes = isinstance(material, c.TravelDraft) and material.request_id
    return c.SealedDraft(
        sealed_id=f"S-{attempt}",
        task_id=TASK,
        draft_attempt=attempt,
        material=material,
        write_extras=c.AmendmentExtras(justification="A visit") if changes else extras[material.workflow],
        material_hash=HASH,
    )


CONFIRMED = c.Confirmation(sealed_id="S-1", confirmation_id="C-1", service_hash=HASH)
MESSAGE = "I sent the timesheet that you confirmed. " * 4
OUTCOME = c.TimesheetOutcome(
    task_id=TASK,
    action="submit",
    policy_ids=("POL-1",),
    receipt_ref="TS-7",
    workflow_state="pending_manager",
    citations=(),
    follow_up_questions=(),
    employee_message=MESSAGE,
    facts=c.TimesheetFacts(week_start=MONDAY, entries=(), confirmed_minutes=0, open_items=()),
)


def kept(*lines: Line, nodes: tuple[Node, ...] = (PERSON, REQUEST), **more: Any) -> Kept:
    given = {"starts": 1, **more}
    return Kept(task_id=TASK, lines=lines, nodes={each.id: each for each in nodes}, **given)
