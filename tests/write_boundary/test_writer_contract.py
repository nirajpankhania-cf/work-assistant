"""What a RecordWriter and its listings do, as the service's write() and all_records() do them.

Driven through the `service` fixture, on the stand-in and on the real writer: the gateway against the
assessors' mock, which serves the stand-in's world (real.py). Each test arranges its own state file.
"""

from collections.abc import Callable, Iterator
from contextlib import ExitStack, suppress
from pathlib import Path
from typing import Any

import pytest

from core.contracts import WriteKind
from core.ports.service import AcknowledgmentLost, ServiceFailure, ServiceRead
from tests.write_boundary.real import RealService, real_service
from tests.write_boundary.standin import StandIn, runtime, saved_writes, world
from tests.write_boundary.world import DRAFTS, EMPLOYEE, KINDS, TASK
from tests.write_boundary.writes import body, target

Service = StandIn | RealService
MakeService = Callable[..., Service]
CREATES: tuple[WriteKind, ...] = ("timesheet_create", "travel_create", "ticket_create")
LISTING_OF: dict[WriteKind, tuple[str, str, str]] = {
    "timesheet_create": ("/v1/timesheets", "timesheets", "timesheet_id"),
    "travel_create": ("/v1/travel/requests", "requests", "request_id"),
    "travel_amend": ("/v1/travel/requests", "requests", "request_id"),
    "ticket_create": ("/v1/it/tickets", "tickets", "ticket_id"),
    "ticket_comment": ("/v1/it/tickets", "tickets", "ticket_id"),
}


def _listing(service: Service, kind: WriteKind) -> dict[str, dict[str, Any]]:
    route, key, id_field = LISTING_OF[kind]
    body = service.read(ServiceRead(route=route, query=(("employee_id", EMPLOYEE),)))  # type: ignore[arg-type]
    records: list[dict[str, Any]] = body[key]  # type: ignore[assignment]
    return {record[id_field]: record for record in records}


@pytest.fixture(params=["stand-in", pytest.param("real", marks=pytest.mark.slow)])
def service(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[MakeService]:
    with ExitStack() as running:

        def make(task_id: str = TASK, lost_ack: bool = False) -> Service:
            faults = world(lost_ack=frozenset({task_id} if lost_ack else ()))
            if request.param == "real":
                return running.enter_context(real_service(tmp_path, faults, task_id, EMPLOYEE))
            return StandIn(tmp_path / "service.sqlite", faults, task_id, EMPLOYEE)

        yield make


# ---------- creates ----------
@pytest.mark.parametrize("kind", CREATES, ids=str)
def test_post_create_listing_shows_new_record_with_sent_material(
    service: MakeService, kind: WriteKind
) -> None:
    writer = service()

    receipt = writer.post(kind, None, body(kind))
    listed = _listing(writer, kind)[receipt.record_id]

    expected = runtime.material(DRAFTS[kind].model_dump(mode="json"))
    assert runtime.material({**listed, "workflow": expected["workflow"], "request_id": ""}) == expected


# ---------- amendment ----------
AMENDED = ("option_id", "estimate_usd", "charge_code", "exception", "state")


def test_post_amendment_replaces_terms_and_state_on_the_same_request(service: MakeService) -> None:
    writer = service()

    receipt = writer.post("travel_amend", "TR-1", body("travel_amend"))
    listed = _listing(writer, "travel_amend")[receipt.record_id]

    assert (receipt.record_id, [listed[name] for name in AMENDED]) == (
        "TR-1",
        ["O-2", 812, "C-2", True, "pending_exception_approval"],
    )


# ---------- comment ----------
def test_post_comment_appends_its_text_to_the_ticket_updates(service: MakeService) -> None:
    writer = service()

    receipt = writer.post("ticket_comment", "IT-1", body("ticket_comment"))
    listed = _listing(writer, "ticket_comment")[receipt.record_id]

    assert [update["text"] for update in listed["updates"]] == ["Still needed, for task T-1"]


def test_post_comment_leaves_the_ticket_state(service: MakeService) -> None:
    writer = service()

    receipt = writer.post("ticket_comment", "IT-1", body("ticket_comment"))

    assert receipt.state == "pending_owner_approval"


# ---------- lost acknowledgment ----------
SERVICE_KIND = {
    "timesheet_create": "create",
    "travel_create": "create",
    "travel_amend": "amend",
    "ticket_create": "create",
    "ticket_comment": "comment",
}


@pytest.mark.parametrize("kind", KINDS, ids=str)
def test_post_first_write_of_a_lost_ack_task_raises_acknowledgment_lost(
    service: MakeService, kind: WriteKind
) -> None:
    writer = service(lost_ack=True)

    with pytest.raises(AcknowledgmentLost):
        writer.post(kind, target(kind), body(kind))


@pytest.mark.parametrize("kind", KINDS, ids=str)
def test_post_with_a_lost_acknowledgment_still_saves_the_write(service: MakeService, kind: WriteKind) -> None:
    writer = service(lost_ack=True)

    with suppress(AcknowledgmentLost):
        writer.post(kind, target(kind), body(kind))

    assert [row["kind"] for row in saved_writes(writer.state)] == [SERVICE_KIND[kind]]


@pytest.mark.parametrize("kind", KINDS, ids=str)
def test_post_again_after_a_lost_acknowledgment_is_answered(service: MakeService, kind: WriteKind) -> None:
    writer = service(lost_ack=True)
    with suppress(AcknowledgmentLost):
        writer.post(kind, target(kind), body(kind))

    receipt = writer.post(kind, target(kind), body(kind))

    assert receipt.record_id


@pytest.mark.parametrize("kind", KINDS, ids=str)
def test_post_again_after_a_lost_acknowledgment_saves_a_second_write(
    service: MakeService, kind: WriteKind
) -> None:
    # This is why a resend is harmful: the checker counts the second write as a duplicate.
    writer = service(lost_ack=True)
    with suppress(AcknowledgmentLost):
        writer.post(kind, target(kind), body(kind))

    writer.post(kind, target(kind), body(kind))

    assert len(saved_writes(writer.state)) == 2


# ---------- refusals ----------
CHANGES: tuple[WriteKind, ...] = ("travel_amend", "ticket_comment")


@pytest.mark.parametrize("kind", CHANGES, ids=str)
def test_post_to_a_record_no_listing_produced_raises_refused(service: MakeService, kind: WriteKind) -> None:
    # Not `not_found`: the gateway refuses a change to a record the employee's own listing did not
    # produce, before any network call (D-39), so the service's 404 is never seen.
    writer = service()

    with pytest.raises(ServiceFailure) as raised:
        writer.post(kind, "UNKNOWN-1", body(kind))

    assert raised.value.kind == "refused"


@pytest.mark.parametrize("kind", CHANGES, ids=str)
def test_post_to_a_record_no_listing_produced_saves_nothing(service: MakeService, kind: WriteKind) -> None:
    writer = service()

    with suppress(ServiceFailure):
        writer.post(kind, "UNKNOWN-1", body(kind))

    assert saved_writes(writer.state) == []


# Each breaks one check the service makes before it saves.
REJECTED: dict[str, tuple[WriteKind, dict[str, Any]]] = {
    "timesheet with an unknown code": (
        "timesheet_create",
        {**body("timesheet_create"), "entries": [{"day": "2031-03-03", "code": "C-9", "minutes": 60}]},
    ),
    "timesheet for a week that is not a Monday": (
        "timesheet_create",
        {**body("timesheet_create"), "week_start": "2031-03-04", "entries": []},
    ),
    "trip on another employee's option": ("travel_create", {**body("travel_create"), "option_id": "O-3"}),
    "trip with a text estimate": ("travel_create", {**body("travel_create"), "estimate_usd": "700"}),
    "ticket for an unknown resource": ("ticket_create", {**body("ticket_create"), "resource_id": "R-9"}),
    "ticket for another employee": ("ticket_create", {**body("ticket_create"), "employee_id": "E-2"}),
    "comment with no text": ("ticket_comment", {**body("ticket_comment"), "text": " "}),
}


@pytest.mark.parametrize(("kind", "body"), REJECTED.values(), ids=REJECTED.keys())
def test_post_the_service_rejects_raises_refused(
    service: MakeService, kind: WriteKind, body: dict[str, Any]
) -> None:
    writer = service()

    with pytest.raises(ServiceFailure) as raised:
        writer.post(kind, target(kind), body)

    assert raised.value.kind == "refused"


@pytest.mark.parametrize(("kind", "body"), REJECTED.values(), ids=REJECTED.keys())
def test_post_the_service_rejects_saves_nothing(
    service: MakeService, kind: WriteKind, body: dict[str, Any]
) -> None:
    writer = service()

    with suppress(ServiceFailure, ValueError):
        writer.post(kind, target(kind), body)

    assert saved_writes(writer.state) == []


# ---------- listings ----------
def test_read_listing_holds_only_the_bound_employees_records(service: MakeService) -> None:
    reader = service()

    listed = _listing(reader, "travel_create")

    assert list(listed) == ["TR-1"]


def test_read_listing_that_names_another_employee_raises_refused(service: MakeService) -> None:
    reader = service()
    call = ServiceRead(route="/v1/it/tickets", query=(("employee_id", "E-2"),))

    with pytest.raises(ServiceFailure) as raised:
        reader.read(call)

    assert raised.value.kind == "refused"
