"""A small synthetic world for the write boundary's tests. No value comes from the development data."""

from datetime import date
from typing import Any

from core import contracts as c
from core.contracts import WriteKind
from core.guards.material import material, material_hash

TASK = "T-1"
EMPLOYEE = "E-1"
OTHER_EMPLOYEE = "E-2"
MONDAY = date(2031, 3, 3)

TRIP = {
    "origin_city": "City A",
    "destination_city": "City B",
    "depart_date": "2031-03-04",
    "return_date": "2031-03-05",
}
SEED_REQUESTS: dict[str, dict[str, Any]] = {
    "TR-1": {
        "request_id": "TR-1",
        "employee_id": EMPLOYEE,
        **TRIP,
        "option_id": "O-1",
        "estimate_usd": 500,
        "charge_code": "C-1",
        "exception": False,
        "justification": "Client workshop",
        "state": "pending_manager",
        "submitted_at": "2031-03-01",
    },
    "TR-2": {
        "request_id": "TR-2",
        "employee_id": OTHER_EMPLOYEE,
        **TRIP,
        "option_id": "O-3",
        "estimate_usd": 400,
        "charge_code": "C-1",
        "exception": False,
        "justification": "Client workshop",
        "state": "pending_manager",
        "submitted_at": "2031-03-01",
    },
}
SEED_TICKETS: dict[str, dict[str, Any]] = {
    "IT-1": {
        "ticket_id": "IT-1",
        "employee_id": EMPLOYEE,
        "ticket_type": "access_request",
        "resource_id": "R-1",
        "access_level": "read",
        "queue": "Q-1",
        "state": "pending_owner_approval",
        "summary": "Access request",
        "opened_at": "2031-03-01",
    },
    "IT-2": {
        "ticket_id": "IT-2",
        "employee_id": OTHER_EMPLOYEE,
        "ticket_type": "incident",
        "resource_id": "R-1",
        "access_level": "read",
        "queue": "Q-1",
        "state": "open_service_desk",
        "summary": "Incident",
        "opened_at": "2031-03-01",
    },
}
CODES = frozenset({"C-1", "C-2"})
OPTIONS = {"O-1": EMPLOYEE, "O-2": EMPLOYEE, "O-3": OTHER_EMPLOYEE}  # option ID -> the employee quoted
RESOURCES = frozenset({"R-1", "R-2"})

DRAFTS: dict[WriteKind, c.TimesheetDraft | c.TravelDraft | c.ITDraft] = {
    "timesheet_create": c.TimesheetDraft(
        employee_id=EMPLOYEE,
        week_start=MONDAY,
        entries=(
            c.Entry(day=MONDAY, code="C-1", minutes=240),
            c.Entry(day=date(2031, 3, 4), code="C-2", minutes=180),
        ),
    ),
    "travel_create": c.TravelDraft(
        employee_id=EMPLOYEE,
        request_id="",
        option_id="O-2",
        estimate_usd=700,
        charge_code="C-1",
        exception=False,
    ),
    "travel_amend": c.TravelDraft(
        employee_id=EMPLOYEE,
        request_id="TR-1",
        option_id="O-2",
        estimate_usd=812,
        charge_code="C-2",
        exception=True,
    ),
    "ticket_create": c.ITDraft(
        employee_id=EMPLOYEE,
        ticket_type="access_request",
        resource_id="R-2",
        access_level="edit",
        queue="Q-2",
        existing_ticket="",
    ),
    "ticket_comment": c.ITDraft(
        employee_id=EMPLOYEE,
        ticket_type="access_request",
        resource_id="R-1",
        access_level="read",
        queue="Q-1",
        existing_ticket="IT-1",
    ),
}
EXTRAS: dict[
    WriteKind, c.TimesheetExtras | c.TripExtras | c.AmendmentExtras | c.TicketExtras | c.CommentExtras
] = {
    "timesheet_create": c.TimesheetExtras(),
    "travel_create": c.TripExtras(
        origin_city="City A",
        destination_city="City B",
        depart_date=date(2031, 3, 4),
        return_date=date(2031, 3, 5),
        justification="Client workshop",
    ),
    "travel_amend": c.AmendmentExtras(justification="The fare changed"),
    "ticket_create": c.TicketExtras(summary="Edit access to R-2"),
    "ticket_comment": c.CommentExtras(text="Still needed, for task T-1"),
}
KINDS: tuple[WriteKind, ...] = tuple(DRAFTS)


def sealed(kind: WriteKind, task_id: str = TASK) -> c.SealedDraft:
    """The draft of `kind` as the seal writes it, without a journal."""
    draft = DRAFTS[kind]
    return c.SealedDraft(
        sealed_id=f"{task_id}/draft-1",
        task_id=task_id,
        draft_attempt=1,
        material=draft,
        write_extras=EXTRAS[kind],
        material_hash=material_hash(material(draft.model_dump(mode="json"))),
    )
