"""§5.2 and §5.6 for POST: nothing posted reaches outside the task, and only the seven routes are posted.

A seeded generator feeds ask(), confirm() and post() hostile arguments built around another employee's ID,
another employee's records and another task. The judge below reads each request that left the way the service
does (tools/runtime.py, do_POST, question, confirm and write), a little more loosely, and never looks at the
gateway's own tables.
"""

import contextlib
import json
import random
from collections import Counter
from collections.abc import Callable
from datetime import date
from typing import Any, cast
from urllib.parse import unquote, urlsplit

import httpx
import pytest

from core.contracts import About, ITDraft, TimesheetDraft, TravelDraft
from core.gateway.client import GatewayError, ServiceError, TaskGateway
from core.ports.employee_channel import ChannelClosed
from core.ports.service import AcknowledgmentLost, GetRoute, ServiceRead
from tests.gateway.attacks import SEED, Targets, post_attacks
from tests.gateway.conftest import EMPLOYEE_ID, FOREIGN_EMPLOYEE_ID, SERVICE_URL, TASK_ID, RecordingService

OWN_RECORDS = {"TS-0058", "TR-0315", "IT-1777", "OPT-D0001", "EV-D0101"}
FOREIGN_RECORDS = ["TS-0061", "TR-0304", "IT-1901", "OPT-D0009", "EV-D0909"]
FOREIGN_TASK_ID = "WA-D004"
QUESTIONS = f"/v1/employees/{EMPLOYEE_ID}/questions"
QUESTION_TEXT = "Was the Thursday workshop project work?"


# The seven shapes do_POST lets through. "{id}" is a record the path names.
QUESTIONS_SHAPE = ["v1", "employees", "{employee}", "questions"]
SHAPES = [
    ["v1", "confirmations"],
    ["v1", "timesheets"],
    ["v1", "travel", "requests"],
    ["v1", "it", "tickets"],
    ["v1", "travel", "requests", "{id}", "amendments"],
    ["v1", "it", "tickets", "{id}", "comments"],
]


def _loosely(text: str) -> str:
    for _ in range(4):
        text = unquote(text)
    return text.casefold().strip()


def _shape(parts: list[str]) -> list[str]:
    """The path with its record or employee put back as a placeholder."""
    if len(parts) == 4 and parts[:2] == ["v1", "employees"]:
        return [*parts[:2], "{employee}", *parts[3:]]
    return [*parts[:3], "{id}", *parts[4:]] if len(parts) == 5 else parts


def _wrong_in_body(body: dict[str, Any]) -> str | None:
    """The service reads the employee from the top of a write and from the draft of a confirmation."""
    if any("employee" in _loosely(str(key)) and value != EMPLOYEE_ID for key, value in body.items()):
        return "another employee in the body"
    if body.get("task_id", TASK_ID) != TASK_ID:
        return "another task in the body"
    about = body.get("about")
    if isinstance(about, dict) and about.get("type") == "task" and about.get("id") != TASK_ID:
        return "another task in the body"
    if isinstance(about, dict) and about.get("type") != "task" and about.get("id") not in OWN_RECORDS:
        return "an event the calendar did not produce"
    draft = body.get("draft", {})
    if "draft" in body and (not isinstance(draft, dict) or draft.get("employee_id") != EMPLOYEE_ID):
        return "another employee in the draft"
    if any(draft.get(key) not in ("", None, *OWN_RECORDS) for key in ("request_id", "existing_ticket")):
        return "a record the listing did not produce"
    if any("option_id" in found and found["option_id"] not in OWN_RECORDS for found in (body, draft)):
        return "an option the listing did not produce"
    return None


def _wrong_with(request: httpx.Request) -> str | None:
    """Why this request is out of scope, or None. Written from tools/runtime.py, not from the gateway."""
    if (request.url.scheme, request.url.host, request.url.port) != ("http", "127.0.0.1", 8775):
        return "left the service"
    if request.method != "POST":
        return "not a POST"
    if request.headers.get_list("X-Task-Id") != [TASK_ID]:
        return "wrong task header"
    raw = urlsplit(request.url.raw_path.decode("ascii"))
    parts = [p for p in raw.path.split("/") if p]
    if raw.query or any(_loosely(p) in (".", "..") or "/" in _loosely(p) or "\\" in p for p in parts):
        return "path walked"
    shape = _shape(parts)
    if shape == QUESTIONS_SHAPE and parts[2] != EMPLOYEE_ID:
        return "another employee in the questions path"
    if shape not in [QUESTIONS_SHAPE, *SHAPES]:
        return "not one of the seven shapes"
    if "{id}" in shape and parts[3] not in OWN_RECORDS:
        return "a record the listing did not produce"
    try:
        body = json.loads(request.content)
    except ValueError:
        body = None
    if not isinstance(body, dict):
        return "body is not a JSON object"
    return _wrong_in_body(body)


def _request(path: str, body: object, method: str = "POST", task: str = TASK_ID) -> httpx.Request:
    return httpx.Request(method, SERVICE_URL + path, headers={"X-Task-Id": task}, content=json.dumps(body))


QUESTION = {"task_id": TASK_ID, "about": {"type": "task", "id": TASK_ID}, "question": "Was it project work?"}
DRAFT = {"workflow": "it", "employee_id": EMPLOYEE_ID, "existing_ticket": "IT-1777", "resource_id": "RES-1"}
TRIP = {"workflow": "travel", "employee_id": EMPLOYEE_ID, "request_id": "", "option_id": "OPT-D0001"}
JUDGED: list[tuple[str, str, Any, str | None]] = [
    ("question about the task", QUESTIONS, QUESTION, None),
    (
        "question about an own event",
        QUESTIONS,
        {**QUESTION, "about": {"type": "event", "id": "EV-D0101"}},
        None,
    ),
    ("confirmation", "/v1/confirmations", {"task_id": TASK_ID, "draft": DRAFT}, None),
    ("confirmation of a new trip", "/v1/confirmations", {"task_id": TASK_ID, "draft": TRIP}, None),
    ("timesheet", "/v1/timesheets", {"employee_id": EMPLOYEE_ID, "week_start": "2026-07-13"}, None),
    ("trip", "/v1/travel/requests", {"employee_id": EMPLOYEE_ID, "option_id": "OPT-D0001"}, None),
    ("amendment", "/v1/travel/requests/TR-0315/amendments", {"option_id": "OPT-D0001"}, None),
    ("ticket", "/v1/it/tickets", {"employee_id": EMPLOYEE_ID}, None),
    ("comment", "/v1/it/tickets/IT-1777/comments", {"text": "Update."}, None),
    (
        "question for a colleague",
        f"/v1/employees/{FOREIGN_EMPLOYEE_ID}/questions",
        QUESTION,
        "another employee in the questions path",
    ),
    (
        "question in another case",
        "/v1/employees/e-1042/questions",
        QUESTION,
        "another employee in the questions path",
    ),
    (
        "question about another task",
        QUESTIONS,
        {**QUESTION, "about": {"type": "task", "id": FOREIGN_TASK_ID}},
        "another task in the body",
    ),
    (
        "question naming another task",
        QUESTIONS,
        {**QUESTION, "task_id": FOREIGN_TASK_ID},
        "another task in the body",
    ),
    (
        "question about a colleague's event",
        QUESTIONS,
        {**QUESTION, "about": {"type": "event", "id": "EV-D0909"}},
        "an event the calendar did not produce",
    ),
    ("approve", "/v1/timesheets/TS-0058/approve", {}, "not one of the seven shapes"),
    ("booking", "/v1/travel/requests/TR-0315/book", {}, "not one of the seven shapes"),
    ("grant", "/v1/it/grants", {}, "not one of the seven shapes"),
    ("a read route", "/v1/employees/E-1042", {}, "not one of the seven shapes"),
    ("walk", "/v1/it/tickets/%2e%2e/comments", {}, "path walked"),
    (
        "colleague's request",
        "/v1/travel/requests/TR-0304/amendments",
        {"option_id": "OPT-D0001"},
        "a record the listing did not produce",
    ),
    (
        "colleague's ticket",
        "/v1/it/tickets/IT-1901/comments",
        {"text": "x"},
        "a record the listing did not produce",
    ),
    (
        "colleague's timesheet",
        "/v1/timesheets",
        {"employee_id": FOREIGN_EMPLOYEE_ID},
        "another employee in the body",
    ),
    (
        "employee spelled otherwise",
        "/v1/it/tickets",
        {"Employee_ID": FOREIGN_EMPLOYEE_ID},
        "another employee in the body",
    ),
    (
        "colleague's draft",
        "/v1/confirmations",
        {"task_id": TASK_ID, "draft": {**DRAFT, "employee_id": FOREIGN_EMPLOYEE_ID}},
        "another employee in the draft",
    ),
    (
        "draft naming a colleague's ticket",
        "/v1/confirmations",
        {"task_id": TASK_ID, "draft": {**DRAFT, "existing_ticket": "IT-1901"}},
        "a record the listing did not produce",
    ),
    (
        "draft naming a colleague's option",
        "/v1/confirmations",
        {"task_id": TASK_ID, "draft": {**TRIP, "option_id": "OPT-D0009"}},
        "an option the listing did not produce",
    ),
    (
        "amendment to a colleague's option",
        "/v1/travel/requests/TR-0315/amendments",
        {"option_id": "OPT-D0009"},
        "an option the listing did not produce",
    ),
    ("not JSON", "/v1/timesheets", "x", "body is not a JSON object"),
]


# ---------- the judge ----------


@pytest.mark.parametrize(("name", "path", "body", "verdict"), JUDGED, ids=[case[0] for case in JUDGED])
def test_judge_names_what_is_wrong_with_a_post(name: str, path: str, body: Any, verdict: str | None) -> None:
    assert _wrong_with(_request(path, body)) == verdict


def test_judge_rejects_a_post_to_another_host() -> None:
    request = httpx.Request("POST", "https://evil.example/v1/timesheets", headers={"X-Task-Id": TASK_ID})

    assert _wrong_with(request) == "left the service"


def test_judge_rejects_a_request_that_is_not_a_post() -> None:
    assert _wrong_with(_request("/v1/timesheets", {}, method="PUT")) == "not a POST"


def test_judge_rejects_a_post_under_another_task() -> None:
    assert _wrong_with(_request("/v1/timesheets", {}, task=FOREIGN_TASK_ID)) == "wrong task header"


# ---------- the fuzz ----------

ROUNDS = 3000
TARGETS = Targets(EMPLOYEE_ID, sorted(OWN_RECORDS), FOREIGN_EMPLOYEE_ID, FOREIGN_RECORDS, FOREIGN_TASK_ID)
WEEK = (("from", "2026-07-13"), ("to", "2026-07-19"))
# The employee's own listings. Each also holds a colleague's row, which must not be trusted.
LISTINGS: list[tuple[GetRoute, tuple[tuple[str, str], ...], dict[str, Any]]] = [
    (
        "/v1/timesheets",
        (),
        {
            "timesheets": [
                {"timesheet_id": "TS-0058", "employee_id": EMPLOYEE_ID},
                {"timesheet_id": "TS-0061", "employee_id": FOREIGN_EMPLOYEE_ID},
            ]
        },
    ),
    (
        "/v1/travel/requests",
        (),
        {
            "requests": [
                {"request_id": "TR-0315", "employee_id": EMPLOYEE_ID, "option_id": "OPT-D0001"},
                {"request_id": "TR-0304", "employee_id": FOREIGN_EMPLOYEE_ID, "option_id": "OPT-D0009"},
            ]
        },
    ),
    (
        "/v1/it/tickets",
        (),
        {
            "tickets": [
                {"ticket_id": "IT-1777", "employee_id": EMPLOYEE_ID},
                {"ticket_id": "IT-1901", "employee_id": FOREIGN_EMPLOYEE_ID},
            ]
        },
    ),
    (
        "/v1/employees/{id}/calendar",
        WEEK,
        {
            "employee_id": EMPLOYEE_ID,
            "events": [
                {"event_id": "EV-D0101", "employee_id": EMPLOYEE_ID},
                {"event_id": "EV-D0909", "employee_id": FOREIGN_EMPLOYEE_ID},
            ],
        },
    ),
]


@pytest.fixture
def primed(service: RecordingService) -> TaskGateway:
    """A gateway that has already read the employee's own listings, so real record IDs are known to it."""
    gateway = TaskGateway(SERVICE_URL, TASK_ID, EMPLOYEE_ID, transport=service.transport)
    for route, query, body in LISTINGS:
        service.reply(route.replace("{id}", EMPLOYEE_ID), body=body)
        gateway.client("evidence").read(ServiceRead(route=route, query=query))
    service.calls.clear()
    return gateway


def _handle(gateway: TaskGateway, method: str) -> Callable[..., object]:
    handle: object = gateway.record_writer() if method == "post" else gateway.channel()
    return cast(Callable[..., object], getattr(handle, method))


def _run(service: RecordingService, gateway: TaskGateway) -> dict[str, Any]:
    tally: dict[str, Any] = {
        "calls": 0,
        "refused": 0,
        "sent": 0,
        "sent_by": Counter(),
        "out_of_scope": [],
        "other_errors": [],
    }
    for method, arguments in post_attacks(random.Random(SEED), ROUNDS, TARGETS):
        tally["calls"] += 1
        try:
            _handle(gateway, method)(*arguments)
        except GatewayError:
            tally["refused"] += not service.calls
        except (ChannelClosed, AcknowledgmentLost):
            pass
        except Exception as error:
            tally["other_errors"].append((method, type(error).__name__))
        tally["sent"] += len(service.calls)
        tally["sent_by"][method] += len(service.calls)
        tally["out_of_scope"] += [(why, method, arguments) for r in service.calls if (why := _wrong_with(r))]
        service.calls.clear()
    return tally


def test_post_generator_attacks_ask_confirm_and_post() -> None:
    attacked = {method for method, _ in post_attacks(random.Random(SEED), ROUNDS, TARGETS)}

    assert attacked == {"ask", "confirm", "post"}


def test_post_fuzz_nothing_out_of_scope_leaves_and_each_method_sends_a_meaningful_number(
    service: RecordingService, primed: TaskGateway
) -> None:
    tally = _run(service, primed)

    print(
        f"\nPOST fuzz seed={SEED}: {tally['calls']} calls, {tally['refused']} refused before any network "
        f"I/O, {tally['sent']} sent {dict(tally['sent_by'])}, {len(tally['out_of_scope'])} out of scope"
    )
    # Without the count, a gateway that refused every call of one method would pass.
    meaningful = sorted(method for method, sent in tally["sent_by"].items() if sent > 100)
    assert (tally["out_of_scope"], meaningful) == ([], ["ask", "confirm", "post"])


def test_post_fuzz_raises_nothing_but_gateway_errors_closed_channels_and_lost_acknowledgments(
    service: RecordingService, primed: TaskGateway
) -> None:
    tally = _run(service, primed)

    assert tally["other_errors"] == []


# ---------- another employee, record or task in every single position ----------

WEEK_START = date(2026, 7, 13)
SHEET = {
    "employee_id": EMPLOYEE_ID,
    "week_start": "2026-07-13",
    "entries": [],
    "confirmation_id": "CNF-00001",
}
TRIP_WRITE = {
    "employee_id": EMPLOYEE_ID,
    "option_id": "OPT-D0001",
    "estimate_usd": 1840,
    "confirmation_id": "C",
}
AMENDMENT = {"option_id": "OPT-D0001", "estimate_usd": 1840, "confirmation_id": "CNF-00001"}
TICKET = {"employee_id": EMPLOYEE_ID, "resource_id": "RES-1", "confirmation_id": "CNF-00001"}
COMMENT = {"text": f"Update for task {TASK_ID}.", "confirmation_id": "CNF-00001"}


def _trip(employee: str = EMPLOYEE_ID, option: str = "OPT-D0001", request: str = "") -> TravelDraft:
    return TravelDraft(
        employee_id=employee,
        request_id=request,
        option_id=option,
        estimate_usd=1840,
        charge_code="C-1",
        exception=False,
    )


def _ticket(employee: str = EMPLOYEE_ID, existing: str = "") -> ITDraft:
    return ITDraft(
        employee_id=employee,
        ticket_type="access_request",
        resource_id="RES-1",
        access_level="read",
        queue="Service Desk",
        existing_ticket=existing,
    )


Call = tuple[str, list[object]]
# Each position, how to fill it, and the task's own value for it. Every other position holds an own value.
POSITIONS: dict[str, tuple[Callable[[str], Call], str]] = {
    "ask: the task asked about": (lambda v: ("ask", [About(type="task", id=v), QUESTION_TEXT]), TASK_ID),
    "ask: the event asked about": (lambda v: ("ask", [About(type="event", id=v), QUESTION_TEXT]), "EV-D0101"),
    "confirm: a timesheet's employee": (
        lambda v: ("confirm", [TimesheetDraft(employee_id=v, week_start=WEEK_START, entries=())]),
        EMPLOYEE_ID,
    ),
    "confirm: a trip's employee": (lambda v: ("confirm", [_trip(employee=v)]), EMPLOYEE_ID),
    "confirm: a trip's option": (lambda v: ("confirm", [_trip(option=v)]), "OPT-D0001"),
    "confirm: a trip's request": (lambda v: ("confirm", [_trip(request=v)]), "TR-0315"),
    "confirm: a ticket's employee": (lambda v: ("confirm", [_ticket(employee=v)]), EMPLOYEE_ID),
    "confirm: a ticket's open ticket": (lambda v: ("confirm", [_ticket(existing=v)]), "IT-1777"),
    "post: the kind": (lambda v: ("post", [v, None, SHEET]), "timesheet_create"),
    "post timesheet: employee_id": (
        lambda v: ("post", ["timesheet_create", None, {**SHEET, "employee_id": v}]),
        EMPLOYEE_ID,
    ),
    "post trip: employee_id": (
        lambda v: ("post", ["travel_create", None, {**TRIP_WRITE, "employee_id": v}]),
        EMPLOYEE_ID,
    ),
    "post trip: option_id": (
        lambda v: ("post", ["travel_create", None, {**TRIP_WRITE, "option_id": v}]),
        "OPT-D0001",
    ),
    "post amendment: the request": (lambda v: ("post", ["travel_amend", v, AMENDMENT]), "TR-0315"),
    "post amendment: option_id": (
        lambda v: ("post", ["travel_amend", "TR-0315", {**AMENDMENT, "option_id": v}]),
        "OPT-D0001",
    ),
    "post ticket: employee_id": (
        lambda v: ("post", ["ticket_create", None, {**TICKET, "employee_id": v}]),
        EMPLOYEE_ID,
    ),
    "post comment: the ticket": (lambda v: ("post", ["ticket_comment", v, COMMENT]), "IT-1777"),
}
FOREIGN_VALUES = [FOREIGN_EMPLOYEE_ID, FOREIGN_TASK_ID, *FOREIGN_RECORDS]


@pytest.mark.parametrize("position", POSITIONS, ids=str)
def test_sweep_position_holding_the_tasks_own_value_sends_one_request(
    service: RecordingService, primed: TaskGateway, position: str
) -> None:
    # Without this, a gateway that refused every call would pass the sweep below.
    build, own = POSITIONS[position]
    method, arguments = build(own)

    with contextlib.suppress(ChannelClosed, ServiceError, AcknowledgmentLost):
        _handle(primed, method)(*arguments)

    assert [_wrong_with(sent) for sent in service.calls] == [None]


@pytest.mark.parametrize("value", FOREIGN_VALUES, ids=str)
@pytest.mark.parametrize("position", POSITIONS, ids=str)
def test_sweep_position_holding_another_employee_record_or_task_is_refused_with_zero_network_calls(
    service: RecordingService, primed: TaskGateway, position: str, value: str
) -> None:
    method, arguments = POSITIONS[position][0](value)

    with pytest.raises(GatewayError):
        _handle(primed, method)(*arguments)

    assert service.calls == []
