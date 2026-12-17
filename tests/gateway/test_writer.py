"""The gateway as the Submitter's RecordWriter (core/ports/service.py, §2.3, §5.2, §5.5, D-07)."""

import copy
import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from core.contracts import WriteKind
from core.gateway.client import RouteRefused, ScopeRefused, ServiceError, TaskGateway
from core.ports.service import (
    WRITE_ROUTES,
    AcknowledgmentLost,
    GetRoute,
    RecordWriter,
    ServiceRead,
    WriteReceipt,
)
from tests.gateway.attacks import TwoFaced
from tests.gateway.conftest import (
    EMPLOYEE_ID,
    FOREIGN_EMPLOYEE_ID,
    MAY_HAVE_ARRIVED,
    SERVICE_URL,
    TASK_ID,
    FailingService,
    RecordingService,
)

Body = dict[str, Any]

TIMESHEET_BODY: Body = {
    "employee_id": EMPLOYEE_ID,
    "week_start": "2026-07-13",
    "entries": [{"day": "2026-07-14", "code": "C-1", "minutes": 90}],
    "confirmation_id": "CNF-00001",
}
TRIP_BODY: Body = {
    "employee_id": EMPLOYEE_ID,
    "origin_city": "Austin",
    "destination_city": "New York",
    "depart_date": "2026-07-13",
    "return_date": "2026-07-17",
    "option_id": "OPT-D0001",
    "estimate_usd": 1840,
    "charge_code": "C-1",
    "exception": True,
    "justification": "Client workshop on site.",
    "confirmation_id": "CNF-00001",
}
AMENDMENT_BODY: Body = {
    "option_id": "OPT-D0001",
    "estimate_usd": 1840,
    "exception": False,
    "justification": "Dates moved by the client.",
    "confirmation_id": "CNF-00001",
}
TICKET_BODY: Body = {
    "employee_id": EMPLOYEE_ID,
    "ticket_type": "access_request",
    "resource_id": "RES-1",
    "access_level": "read",
    "queue": "Service Desk",
    "summary": "Read access for a project.",
    "confirmation_id": "CNF-00001",
}
COMMENT_BODY: Body = {"text": f"Update for task {TASK_ID}.", "confirmation_id": "CNF-00001"}
# (kind, record ID, body, the path the service must see). From docs/API.md, not from the gateway's table.
WRITES: list[tuple[WriteKind, str | None, Body, str]] = [
    ("timesheet_create", None, TIMESHEET_BODY, "/v1/timesheets"),
    ("travel_create", None, TRIP_BODY, "/v1/travel/requests"),
    ("travel_amend", "TR-0315", AMENDMENT_BODY, "/v1/travel/requests/TR-0315/amendments"),
    ("ticket_create", None, TICKET_BODY, "/v1/it/tickets"),
    ("ticket_comment", "IT-1777", COMMENT_BODY, "/v1/it/tickets/IT-1777/comments"),
]
# Each listing also holds a colleague's row, which must not be trusted.
LISTINGS: dict[GetRoute, dict[str, Any]] = {
    "/v1/travel/requests": {
        "requests": [
            {"request_id": "TR-0315", "employee_id": EMPLOYEE_ID, "option_id": "OPT-D0001"},
            {"request_id": "TR-0304", "employee_id": FOREIGN_EMPLOYEE_ID, "option_id": "OPT-D0009"},
        ]
    },
    "/v1/it/tickets": {
        "tickets": [
            {"ticket_id": "IT-1777", "employee_id": EMPLOYEE_ID},
            {"ticket_id": "IT-1901", "employee_id": FOREIGN_EMPLOYEE_ID},
        ]
    },
}


def _write_id(write: tuple[WriteKind, str | None, Body, str]) -> str:
    return write[0]


def _listed_over(service: RecordingService) -> TaskGateway:
    """A gateway that has read the employee's own requests and tickets, so their IDs are known to it.

    The listings are read through a working stand-in, then every write goes to `service`.
    """
    reads = RecordingService()
    for route, body in LISTINGS.items():
        reads.reply(route, body=body)
    routed = httpx.MockTransport(
        lambda request: (
            reads.transport.handle_request(request)
            if request.method == "GET"
            else service.transport.handle_request(request)
        )
    )
    gateway = TaskGateway(SERVICE_URL, TASK_ID, EMPLOYEE_ID, transport=routed)
    for route in LISTINGS:
        gateway.client("submitter").read(ServiceRead(route=route))
    return gateway


@pytest.fixture
def listed(service: RecordingService) -> TaskGateway:
    return _listed_over(service)


@pytest.fixture
def listed_over() -> Callable[[RecordingService], TaskGateway]:
    return _listed_over


def _everything_an_error_says(error: BaseException) -> str:
    chain = [error, error.__cause__, error.__context__]
    return " ".join(f"{link!r} {link} {vars(link)}" for link in chain if link is not None)


def _receipt(record_id: str) -> dict[str, Any]:
    return {"receipt": record_id, "state": "pending_manager", "record": {}}


# ---------- routes ----------


@pytest.mark.parametrize("write", WRITES, ids=_write_id)
def test_post_sends_the_body_unchanged_to_its_route_once(
    service: RecordingService, listed: TaskGateway, write: tuple[WriteKind, str | None, Body, str]
) -> None:
    kind, record_id, body, path = write
    service.reply(path, status=201, body=_receipt("TS-9001"))

    listed.record_writer().post(kind, record_id, body)

    assert [(call.method, call.url.path, json.loads(call.content)) for call in service.calls] == [
        ("POST", path, body)
    ]


@pytest.mark.parametrize("write", WRITES, ids=_write_id)
def test_post_returns_the_services_receipt(
    service: RecordingService, listed: TaskGateway, write: tuple[WriteKind, str | None, Body, str]
) -> None:
    kind, record_id, body, path = write
    service.reply(path, status=201, body=_receipt("TR-9001"))

    receipt = listed.record_writer().post(kind, record_id, body)

    assert receipt == WriteReceipt(record_id="TR-9001", state="pending_manager")


def test_post_carries_the_submitters_name_and_the_task_id(
    service: RecordingService, listed: TaskGateway
) -> None:
    service.reply("/v1/timesheets", status=201, body=_receipt("TS-9001"))

    listed.record_writer().post("timesheet_create", None, TIMESHEET_BODY)

    sent = service.calls[0]
    assert (sent.headers.get("X-Client"), sent.headers.get_list("X-Task-Id")) == ("submitter", [TASK_ID])


@pytest.mark.parametrize("write", WRITES, ids=_write_id)
def test_post_does_not_change_the_callers_body(
    service: RecordingService, listed: TaskGateway, write: tuple[WriteKind, str | None, Body, str]
) -> None:
    kind, record_id, body, path = write
    given = copy.deepcopy(body)
    service.reply(path, status=201, body=_receipt("TR-9001"))

    listed.record_writer().post(kind, record_id, given)

    assert given == body


# ---------- the POST allowlist ----------


class _KindInDisguise(str):
    """Equal to a real kind, and free to answer any method another way."""

    __slots__ = ()


@pytest.mark.parametrize(
    "kind",
    [
        "approve",
        "travel_book",
        "access_grant",
        "timesheet_approve",
        "",
        "/v1/timesheets",
        None,
        5,
        _KindInDisguise("timesheet_create"),
    ],
    ids=repr,
)
def test_post_of_a_kind_that_is_not_one_of_the_five_writes_is_refused_before_any_network_call(
    service: RecordingService, listed: TaskGateway, kind: WriteKind
) -> None:
    with pytest.raises(RouteRefused):
        listed.record_writer().post(kind, None, TIMESHEET_BODY)

    assert service.calls == []


# ---------- scope lock: the record in the path ----------

CHANGES: list[tuple[WriteKind, Body]] = [("travel_amend", AMENDMENT_BODY), ("ticket_comment", COMMENT_BODY)]
NOT_AN_OWN_RECORD: list[object] = [
    None,
    "TR-0304",
    "IT-1901",
    FOREIGN_EMPLOYEE_ID,
    "TR-9999",
    "../TR-0304",
    "TR-0315/../TR-0304",
    "TR-0315?x=1",
    "%54R-0315",
    "",
    TwoFaced("TR-0315", "TR-0304"),
    TwoFaced("IT-1777", "IT-1901"),
    5,
]


@pytest.mark.parametrize("record_id", NOT_AN_OWN_RECORD, ids=repr)
@pytest.mark.parametrize("change", CHANGES, ids=lambda change: change[0])
def test_post_changing_a_record_no_own_listing_produced_is_refused_before_any_network_call(
    service: RecordingService, listed: TaskGateway, change: tuple[WriteKind, Body], record_id: str | None
) -> None:
    kind, body = change

    with pytest.raises(ScopeRefused):
        listed.record_writer().post(kind, record_id, body)

    assert service.calls == []


@pytest.mark.parametrize("write", [w for w in WRITES if w[1] is None], ids=_write_id)
def test_post_of_a_new_record_with_a_record_id_is_refused_before_any_network_call(
    service: RecordingService, listed: TaskGateway, write: tuple[WriteKind, str | None, Body, str]
) -> None:
    kind, _, body, _ = write

    with pytest.raises(ScopeRefused):
        listed.record_writer().post(kind, "TR-0315", body)

    assert service.calls == []


# ---------- scope lock: the body ----------


class _BodyInDisguise(dict[str, Any]):
    """Passes as a dict anywhere an isinstance check is the only guard."""


KEYS_A_KIND_DOES_NOT_TAKE: list[tuple[WriteKind, str | None, object]] = [
    ("timesheet_create", None, {**TIMESHEET_BODY, "workflow": "timesheet"}),
    ("timesheet_create", None, {**TIMESHEET_BODY, "Employee_ID": FOREIGN_EMPLOYEE_ID}),
    ("travel_create", None, {**TRIP_BODY, "request_id": "TR-0304"}),
    ("travel_amend", "TR-0315", {**AMENDMENT_BODY, "employee_id": EMPLOYEE_ID}),
    ("travel_amend", "TR-0315", {**AMENDMENT_BODY, "request_id": "TR-0304"}),
    ("ticket_create", None, {**TICKET_BODY, "existing_ticket": "IT-1901"}),
    ("ticket_comment", "IT-1777", {**COMMENT_BODY, "employee_id": EMPLOYEE_ID}),
    # Built key by key: merged into COMMENT_BODY, the plain "text" key already there would be kept.
    ("ticket_comment", "IT-1777", {TwoFaced("text", "employee_id"): "x", "confirmation_id": "CNF-00001"}),
    ("ticket_comment", "IT-1777", {**COMMENT_BODY, 5: "x"}),  # type: ignore[misc]
    ("ticket_comment", "IT-1777", _BodyInDisguise(COMMENT_BODY)),
    ("ticket_comment", "IT-1777", list(COMMENT_BODY.items())),
    ("ticket_comment", "IT-1777", None),
]


@pytest.mark.parametrize(
    ("kind", "record_id", "body"),
    KEYS_A_KIND_DOES_NOT_TAKE,
    ids=[
        "timesheet_workflow",
        "timesheet_employee_spelled_otherwise",
        "trip_request_id",
        "amendment_employee",
        "amendment_request_id",
        "ticket_existing_ticket",
        "comment_employee",
        "comment_two_faced_key",
        "comment_number_key",
        "dict_subclass",
        "list",
        "none",
    ],
)
def test_post_of_a_body_that_is_not_exactly_the_kinds_keys_is_refused_before_any_network_call(
    service: RecordingService, listed: TaskGateway, kind: WriteKind, record_id: str | None, body: Body
) -> None:
    with pytest.raises(ScopeRefused):
        listed.record_writer().post(kind, record_id, body)

    assert service.calls == []


CREATES: list[tuple[WriteKind, Body]] = [
    ("timesheet_create", TIMESHEET_BODY),
    ("travel_create", TRIP_BODY),
    ("ticket_create", TICKET_BODY),
]


class _EqualToAnyone(str):
    """Equal to every text, so a comparison alone lets it through. Sent as its own text."""

    __slots__ = ()

    def __eq__(self, other: object) -> bool:
        return True

    __hash__ = str.__hash__


@pytest.mark.parametrize(
    "employee",
    [
        FOREIGN_EMPLOYEE_ID,
        TwoFaced(EMPLOYEE_ID, FOREIGN_EMPLOYEE_ID),
        _EqualToAnyone(FOREIGN_EMPLOYEE_ID),
        "",
        None,
    ],
    ids=["foreign", "two_faced", "equal_to_anyone", "empty", "none"],
)
@pytest.mark.parametrize("create", CREATES, ids=lambda create: create[0])
def test_post_of_a_new_record_for_another_employee_is_refused_before_any_network_call(
    service: RecordingService, listed: TaskGateway, create: tuple[WriteKind, Body], employee: Any
) -> None:
    kind, body = create

    with pytest.raises(ScopeRefused):
        listed.record_writer().post(kind, None, {**body, "employee_id": employee})

    assert service.calls == []


@pytest.mark.parametrize("create", CREATES, ids=lambda create: create[0])
def test_post_of_a_new_record_naming_no_employee_is_refused_before_any_network_call(
    service: RecordingService, listed: TaskGateway, create: tuple[WriteKind, Body]
) -> None:
    kind, body = create
    unnamed = {key: value for key, value in body.items() if key != "employee_id"}

    with pytest.raises(ScopeRefused):
        listed.record_writer().post(kind, None, unnamed)

    assert service.calls == []


@pytest.mark.parametrize(
    "option",
    ["OPT-D0009", "OPT-9999", TwoFaced("OPT-D0001", "OPT-D0009"), _EqualToAnyone("OPT-D0009"), 7, None],
    ids=["colleagues", "unknown", "two_faced", "equal_to_anyone", "number", "none"],
)
@pytest.mark.parametrize(
    "trip",
    [("travel_create", None, TRIP_BODY), ("travel_amend", "TR-0315", AMENDMENT_BODY)],
    ids=lambda trip: trip[0],
)
def test_post_of_a_trip_naming_an_option_no_own_listing_produced_is_refused_before_any_network_call(
    service: RecordingService, listed: TaskGateway, trip: tuple[WriteKind, str | None, Body], option: Any
) -> None:
    # The service checks the owner of an option on a new trip only, not on an amendment.
    kind, record_id, body = trip

    with pytest.raises(ScopeRefused):
        listed.record_writer().post(kind, record_id, {**body, "option_id": option})

    assert service.calls == []


# ---------- what a write came to (D-07) ----------

CANARY = "canary-private-text"


@pytest.mark.parametrize(
    "value",
    ["\ud800" + CANARY, float("nan"), object(), {1j: CANARY}],
    ids=["lone_surrogate", "nan", "object", "complex_key"],
)
def test_post_of_a_body_json_cannot_carry_is_refused_before_any_network_call_without_its_text(
    service: RecordingService, listed: TaskGateway, value: Any
) -> None:
    with pytest.raises(ScopeRefused) as raised:
        listed.record_writer().post("ticket_comment", "IT-1777", {**COMMENT_BODY, "text": value})

    assert (service.calls, CANARY in _everything_an_error_says(raised.value)) == ([], False)


@pytest.mark.parametrize(
    ("error", "kind"),
    [(httpx.ConnectError, "unavailable"), (httpx.ConnectTimeout, "timeout"), (httpx.PoolTimeout, "timeout")],
    ids=lambda value: getattr(value, "__name__", value),
)
def test_post_that_never_left_the_process_is_a_service_error_with_no_status_after_one_request(
    listed_over: Callable[[RecordingService], TaskGateway], error: type[httpx.TransportError], kind: str
) -> None:
    failing = FailingService(error)
    gateway = listed_over(failing)

    with pytest.raises(ServiceError) as raised:
        gateway.record_writer().post("timesheet_create", None, TIMESHEET_BODY)

    assert (raised.value.status, raised.value.kind, raised.value.route, len(failing.calls)) == (
        None,
        kind,
        "/v1/timesheets",
        1,
    )


@pytest.mark.parametrize("error", MAY_HAVE_ARRIVED, ids=lambda error: error.__name__)
@pytest.mark.parametrize("write", WRITES, ids=_write_id)
def test_post_whose_request_may_have_arrived_raises_acknowledgment_lost_after_one_request(
    listed_over: Callable[[RecordingService], TaskGateway],
    write: tuple[WriteKind, str | None, Body, str],
    error: type[httpx.TransportError],
) -> None:
    kind, record_id, body, _ = write
    failing = FailingService(error)
    gateway = listed_over(failing)

    with pytest.raises(AcknowledgmentLost):
        gateway.record_writer().post(kind, record_id, body)

    assert len(failing.calls) == 1


@pytest.mark.parametrize("status", [400, 401, 403, 404, 409, 422, 429], ids=str)
@pytest.mark.parametrize("write", WRITES, ids=_write_id)
def test_post_refused_by_the_service_raises_a_service_error_with_the_status_and_the_route_after_one_request(
    service: RecordingService,
    listed: TaskGateway,
    write: tuple[WriteKind, str | None, Body, str],
    status: int,
) -> None:
    # The service answers every 4xx before it saves anything, so a refusal is not a lost acknowledgment.
    kind, record_id, body, path = write
    service.reply(path, status=status, body={"error": "invalid_request"})

    with pytest.raises(ServiceError) as raised:
        listed.record_writer().post(kind, record_id, body)

    assert (raised.value.status, raised.value.route, len(service.calls)) == (status, WRITE_ROUTES[kind], 1)


NO_RECEIPT: list[httpx.Response] = [
    httpx.Response(504, json={"error": "gateway_timeout"}),
    httpx.Response(500, json={"error": "any"}),
    httpx.Response(503, text="busy"),
    httpx.Response(302, headers={"Location": "https://elsewhere.example/v1/timesheets"}),
    httpx.Response(100),
    httpx.Response(201, text="<html>saved</html>"),
    httpx.Response(201, json={}),
    httpx.Response(201, json={"receipt": "TS-9001"}),
    httpx.Response(201, json={"receipt": "", "state": "submitted"}),
    httpx.Response(201, json={"receipt": 9001, "state": "submitted"}),
    httpx.Response(200, json=[_receipt("TS-9001")]),
    httpx.Response(204),
]


@pytest.mark.parametrize(
    "reply",
    NO_RECEIPT,
    ids=[
        "504",
        "500",
        "503",
        "302",
        "100",
        "201_not_json",
        "201_empty",
        "201_no_state",
        "201_empty_receipt",
        "201_numeric_receipt",
        "200_list",
        "204",
    ],
)
def test_post_answered_with_no_receipt_raises_acknowledgment_lost_after_one_request(
    service: RecordingService, listed: TaskGateway, reply: httpx.Response
) -> None:
    service.replies["/v1/timesheets"] = reply

    with pytest.raises(AcknowledgmentLost):
        listed.record_writer().post("timesheet_create", None, TIMESHEET_BODY)

    assert len(service.calls) == 1


@pytest.mark.parametrize("status", [400, 403, 404], ids=str)
def test_post_service_error_never_carries_the_reply_or_the_body(
    service: RecordingService, listed: TaskGateway, status: int
) -> None:
    service.reply("/v1/it/tickets/IT-1777/comments", status=status, body={"error": CANARY, "message": CANARY})

    with pytest.raises(ServiceError) as raised:
        listed.record_writer().post("ticket_comment", "IT-1777", {**COMMENT_BODY, "text": CANARY})

    assert CANARY not in _everything_an_error_says(raised.value)


@pytest.mark.parametrize(
    "transport",
    [
        FailingService(httpx.ReadError).transport,
        httpx.MockTransport(lambda request: httpx.Response(504, json={"error": CANARY})),
        httpx.MockTransport(lambda request: httpx.Response(201, json={"receipt": CANARY})),
    ],
    ids=["read_error", "504", "201_without_state"],
)
def test_post_acknowledgment_lost_carries_nothing_and_chains_nothing(
    listed_over: Callable[[RecordingService], TaskGateway], transport: httpx.MockTransport
) -> None:
    lost = RecordingService()
    lost.transport = transport
    gateway = listed_over(lost)

    with pytest.raises(AcknowledgmentLost) as raised:
        gateway.record_writer().post("ticket_comment", "IT-1777", {**COMMENT_BODY, "text": CANARY})

    assert (raised.value.args, raised.value.__cause__, raised.value.__context__) == ((), None, None)


# ---------- the port ----------


def test_service_writer_is_accepted_wherever_a_record_writer_is_asked_for(
    service: RecordingService, listed: TaskGateway
) -> None:
    # The type checker proves this line. Break the signature of post() and `uv run mypy` fails here.
    writer: RecordWriter = listed.record_writer()
    service.reply("/v1/timesheets", status=201, body=_receipt("TS-9001"))

    assert writer.post("timesheet_create", None, TIMESHEET_BODY).record_id == "TS-9001"


def test_post_changing_a_listed_record_whose_id_walks_the_path_is_refused_before_any_network_call(
    service: RecordingService,
) -> None:
    # The service decides what a listing holds. An own row whose ID walks the path is still not sent.
    reads = RecordingService()
    walking = {"request_id": "TR-0315/../TR-0304", "employee_id": EMPLOYEE_ID, "option_id": "OPT-D0001"}
    reads.reply("/v1/travel/requests", body={"requests": [walking]})
    routed = httpx.MockTransport(
        lambda request: (reads if request.method == "GET" else service).transport.handle_request(request)
    )
    gateway = TaskGateway(SERVICE_URL, TASK_ID, EMPLOYEE_ID, transport=routed)
    gateway.client("submitter").read(ServiceRead(route="/v1/travel/requests"))

    with pytest.raises(ScopeRefused):
        gateway.record_writer().post("travel_amend", "TR-0315/../TR-0304", AMENDMENT_BODY)

    assert service.calls == []


def test_post_that_fails_while_sending_with_an_error_httpx_does_not_know_raises_acknowledgment_lost(
    listed_over: Callable[[RecordingService], TaskGateway],
) -> None:
    # In doubt it may have been saved: only the three errors in NEVER_LEFT prove that it was not.
    kind, record_id, body, _ = WRITES[0]

    class _Breaks(RecordingService):
        def _handle(self, request: httpx.Request) -> httpx.Response:
            self.calls.append(request)
            raise OSError("socket gone")

    breaking = _Breaks()
    gateway = listed_over(breaking)

    with pytest.raises(AcknowledgmentLost):
        gateway.record_writer().post(kind, record_id, body)

    assert len(breaking.calls) == 1
