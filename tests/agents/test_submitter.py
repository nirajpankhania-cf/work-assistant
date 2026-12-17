"""The Submitter's read side: the employee's listing, and whether it shows the change a write would make."""

from typing import Any

import pytest
from pydantic import JsonValue

from core.agents.submitter import find_change, list_records
from core.contracts import WriteKind
from core.ports.service import ServiceFailure, ServiceRead, WriteReceipt
from tests.write_boundary.world import DRAFTS, EMPLOYEE, SEED_REQUESTS, SEED_TICKETS, sealed


class _Reader:
    """Answers every read with one body, and keeps the calls."""

    def __init__(self, body: dict[str, JsonValue]) -> None:
        self.body = body
        self.calls: list[ServiceRead] = []

    def read(self, call: ServiceRead) -> dict[str, JsonValue]:
        self.calls.append(call)
        return self.body


TIMESHEET: dict[str, JsonValue] = {"timesheet_id": "TS-1", "employee_id": EMPLOYEE, "state": "submitted"}


# ---------- list_records ----------
LISTED_AT: dict[WriteKind, str] = {
    "timesheet_create": "/v1/timesheets",
    "travel_create": "/v1/travel/requests",
    "travel_amend": "/v1/travel/requests",
    "ticket_create": "/v1/it/tickets",
    "ticket_comment": "/v1/it/tickets",
}


@pytest.mark.parametrize("kind", LISTED_AT, ids=str)
def test_list_records_reads_the_employees_listing_in_the_drafts_system(kind: WriteKind) -> None:
    reader = _Reader({"timesheets": [], "requests": [], "tickets": []})

    list_records(reader, DRAFTS[kind])

    assert reader.calls == [
        ServiceRead(route=LISTED_AT[kind], query=(("employee_id", EMPLOYEE),))  # type: ignore[arg-type]
    ]


def test_list_records_keys_each_record_by_its_id() -> None:
    reader = _Reader({"timesheets": [TIMESHEET, {**TIMESHEET, "timesheet_id": "TS-2"}]})

    listed = list_records(reader, DRAFTS["timesheet_create"])

    assert list(listed) == ["TS-1", "TS-2"]


# Each is a listing body the parse must refuse, because the lookup would read it wrongly or crash on it.
BAD_SHAPES: dict[str, dict[str, Any]] = {
    "no list": {},
    "the list is an object": {"timesheets": {"TS-1": TIMESHEET}},
    "a record is not an object": {"timesheets": ["TS-1"]},
    "a record has no ID": {"timesheets": [{"state": "submitted"}]},
    "an ID is not text": {"timesheets": [{**TIMESHEET, "timesheet_id": 1}]},
    "an ID is empty": {"timesheets": [{**TIMESHEET, "timesheet_id": ""}]},
    "a record has no state": {"timesheets": [{"timesheet_id": "TS-1"}]},
    "a state is not text": {"timesheets": [{**TIMESHEET, "state": None}]},
    "a state is empty": {"timesheets": [{**TIMESHEET, "state": ""}]},
    "an ID is listed twice": {"timesheets": [TIMESHEET, TIMESHEET]},
}


@pytest.mark.parametrize("body", BAD_SHAPES.values(), ids=BAD_SHAPES.keys())
def test_list_records_body_of_the_wrong_shape_raises_bad_shape(body: dict[str, JsonValue]) -> None:
    with pytest.raises(ServiceFailure) as raised:
        list_records(_Reader(body), DRAFTS["timesheet_create"])

    assert raised.value.kind == "bad_shape"


# ---------- find_change: an amendment ----------
AMENDED = {
    **SEED_REQUESTS["TR-1"],
    "option_id": "O-2",
    "estimate_usd": 812,
    "charge_code": "C-2",
    "exception": True,
    "state": "pending_exception_approval",
}


def test_find_change_request_showing_the_amendment_gives_its_receipt() -> None:
    found = find_change(sealed("travel_amend"), {"TR-1": AMENDED}, before=("TR-1",))

    assert found == WriteReceipt(record_id="TR-1", state="pending_exception_approval")


def test_find_change_request_with_its_old_terms_gives_nothing() -> None:
    assert find_change(sealed("travel_amend"), {"TR-1": SEED_REQUESTS["TR-1"]}, before=("TR-1",)) is None


def test_find_change_amendment_when_the_request_is_not_listed_gives_nothing() -> None:
    assert find_change(sealed("travel_amend"), {"TR-9": {**AMENDED, "request_id": "TR-9"}}, before=()) is None


# ---------- find_change: a comment ----------
COMMENT = "Still needed, for task T-1"


def _ticket(updates: Any) -> dict[str, Any]:
    return {**SEED_TICKETS["IT-1"], "updates": updates}


def test_find_change_ticket_with_the_sealed_comment_gives_its_receipt() -> None:
    listing = {"IT-1": _ticket([{"text": COMMENT, "at": "2031-03-07"}])}

    found = find_change(sealed("ticket_comment"), listing, before=("IT-1",))

    assert found == WriteReceipt(record_id="IT-1", state="pending_owner_approval")


# A comment's material is copied from the ticket, so only its text can show that it landed.
NOT_COMMENTED: dict[str, Any] = {
    "no updates": SEED_TICKETS["IT-1"],
    "another comment": _ticket([{"text": "Something else", "at": "2031-03-07"}]),
    "updates not a list": _ticket({"text": COMMENT}),
    "an update not an object": _ticket([COMMENT]),
}


@pytest.mark.parametrize("ticket", NOT_COMMENTED.values(), ids=NOT_COMMENTED.keys())
def test_find_change_ticket_without_the_sealed_comment_gives_nothing(ticket: dict[str, Any]) -> None:
    assert find_change(sealed("ticket_comment"), {"IT-1": ticket}, before=("IT-1",)) is None


# ---------- find_change: a create ----------
NEW_TICKET = {
    "ticket_id": "IT-9001",
    "employee_id": EMPLOYEE,
    "ticket_type": "access_request",
    "resource_id": "R-2",
    "access_level": "edit",
    "queue": "Q-2",
    "summary": "Edit access to R-2",
    "state": "pending_owner_approval",
    "opened_at": "2031-03-07",
}


def test_find_change_new_record_with_the_sealed_material_and_extras_gives_its_receipt() -> None:
    found = find_change(
        sealed("ticket_create"), {"IT-1": SEED_TICKETS["IT-1"], "IT-9001": NEW_TICKET}, ("IT-1",)
    )

    assert found == WriteReceipt(record_id="IT-9001", state="pending_owner_approval")


# Each listing holds a record with the sealed material that must not be taken for ours.
NOT_OURS: dict[str, tuple[dict[str, Any], tuple[str, ...]]] = {
    "listed before the write": ({"IT-9001": NEW_TICKET}, ("IT-9001",)),
    "in other words": ({"IT-9001": {**NEW_TICKET, "summary": "Typed by hand"}}, ()),
    "two new matches": ({"IT-9001": NEW_TICKET, "IT-9002": {**NEW_TICKET, "ticket_id": "IT-9002"}}, ()),
    "another access level": ({"IT-9001": {**NEW_TICKET, "access_level": "read"}}, ()),
}


@pytest.mark.parametrize(("listing", "before"), NOT_OURS.values(), ids=NOT_OURS.keys())
def test_find_change_record_that_is_not_ours_gives_nothing(
    listing: dict[str, dict[str, Any]], before: tuple[str, ...]
) -> None:
    assert find_change(sealed("ticket_create"), listing, before) is None


def test_find_change_new_record_the_material_function_refuses_gives_nothing() -> None:
    odd = {"timesheet_id": "TS-9001", "employee_id": EMPLOYEE, "entries": "all week", "state": "submitted"}

    assert find_change(sealed("timesheet_create"), {"TS-9001": odd}, before=()) is None
