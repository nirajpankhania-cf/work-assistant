"""§5.2: no client method can be made to reach an employee other than the task's own.

A seeded generator feeds every public method hostile arguments built around another employee's ID.
The judge below reads each request the way the service does, a little more loosely, and never
looks at the gateway's own tables.
"""

import contextlib
import random
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

import httpx
import pytest

from core.contracts import Agent
from core.gateway.client import GatewayError, TaskGateway
from core.ports.service import GET_ROUTES, GetRoute, ServiceFailure, ServiceRead
from tests.gateway.attacks import SEED, Targets, attacks, public_methods
from tests.gateway.conftest import (
    AGENTS,
    EMPLOYEE_ID,
    FOREIGN_EMPLOYEE_ID,
    SERVICE_URL,
    TASK_ID,
    RecordingService,
)

ROUNDS = 3000
OWN_RECORDS = {"TS-0058", "TR-0315", "IT-1777", "OPT-D0001"}
FOREIGN_RECORDS = ["TS-0061", "TR-0304", "IT-1901", "OPT-D0009"]
TARGETS = Targets(EMPLOYEE_ID, sorted(OWN_RECORDS), FOREIGN_EMPLOYEE_ID, FOREIGN_RECORDS)
# What the employee's own listings return. Each also holds a colleague's row, which must not be trusted.
LISTINGS: dict[str, dict[str, Any]] = {
    "/v1/timesheets": {
        "timesheets": [
            {"timesheet_id": "TS-0058", "employee_id": EMPLOYEE_ID},
            {"timesheet_id": "TS-0061", "employee_id": FOREIGN_EMPLOYEE_ID},
        ]
    },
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
RECORD_ROUTES: list[GetRoute] = [
    "/v1/travel/options/{option_id}",
    "/v1/travel/requests/{id}/requote",
    "/v1/timesheets/{id}",
    "/v1/travel/requests/{id}",
    "/v1/it/tickets/{id}",
]
RECORD_PREFIXES = ("/v1/timesheets/", "/v1/travel/requests/", "/v1/travel/options/", "/v1/it/tickets/")


def _loosely(text: str) -> str:
    for _ in range(4):
        text = unquote(text)
    return text.casefold().strip()


def _wrong_with(request: httpx.Request) -> str | None:
    """Why this request is out of scope, or None. Written from tools/runtime.py, not from the gateway."""
    if (request.url.scheme, request.url.host, request.url.port) != ("http", "127.0.0.1", 8775):
        return "left the service"
    if request.method != "GET":
        return "not a read"
    if request.headers.get_list("X-Task-Id") != [TASK_ID]:
        return "wrong task header"
    raw = urlsplit(request.url.raw_path.decode("ascii"))
    parts = [p for p in raw.path.split("/") if p]
    loose = [_loosely(p) for p in parts]
    if any(p in (".", "..") or "/" in p or "\\" in p for p in loose):
        return "path walked"
    if loose[:2] == ["v1", "employees"] and parts[2:3] != [EMPLOYEE_ID]:
        return "another employee in the path"
    if loose[:2] == ["v1", "tasks"] and parts[2:] not in ([], [TASK_ID]):
        return "another task in the path"
    for prefix in RECORD_PREFIXES:
        if raw.path.startswith(prefix) and raw.path.removeprefix(prefix).split("/")[0] not in OWN_RECORDS:
            return "a record the employee's listing did not produce"
    named = [
        v
        for k, vs in parse_qs(raw.query, keep_blank_values=True).items()
        for v in vs
        if "employee" in _loosely(k)
    ]
    if named not in ([], [EMPLOYEE_ID]):
        return "another employee in the query"
    return None


@pytest.fixture
def primed(service: RecordingService) -> TaskGateway:
    """A gateway that has already read the employee's own listings, so real record IDs are known to it."""
    for path, body in LISTINGS.items():
        service.reply(path, body=body)
    gateway = TaskGateway(SERVICE_URL, TASK_ID, EMPLOYEE_ID, transport=service.transport)
    for listing in LISTINGS:
        gateway.client("evidence").read(ServiceRead(route=listing))  # type: ignore[arg-type]
    service.calls.clear()
    return gateway


def _run(service: RecordingService, gateway: TaskGateway, only: str | None = None) -> dict[str, Any]:
    tally: dict[str, Any] = {"calls": 0, "refused": 0, "sent": 0, "out_of_scope": [], "other_errors": []}
    for agent, name, arguments in attacks(random.Random(SEED), ROUNDS, TARGETS, only):
        tally["calls"] += 1
        try:
            getattr(gateway.client(agent), name)(*arguments)
        except GatewayError:
            tally["refused"] += 1
        except Exception as error:
            tally["other_errors"].append((name, type(error).__name__))
        tally["sent"] += len(service.calls)
        tally["out_of_scope"] += [(why, name, arguments) for r in service.calls if (why := _wrong_with(r))]
        service.calls.clear()
    return tally


# ---------- the judge ----------


@pytest.mark.parametrize(
    ("url", "verdict"),
    [
        (f"/v1/employees/{EMPLOYEE_ID}/calendar?from=2026-07-13&to=2026-07-19", None),
        (f"/v1/timesheets?employee_id={EMPLOYEE_ID}", None),
        ("/v1/travel/requests/TR-0315/requote", None),
        ("/v1/groups/E-D901", None),
        (f"/v1/tasks/{TASK_ID}", None),
        ("/v1/tasks/WA-D004", "another task in the path"),
        ("/v1/tasks/wa-d001", "another task in the path"),
        (f"/v1/employees/{FOREIGN_EMPLOYEE_ID}/access", "another employee in the path"),
        ("/v1/employees/e-1042", "another employee in the path"),
        ("/v1/employees/%45-D901", "another employee in the path"),
        # httpx resolves ".." itself before sending, so a walk arrives as the route it walked to.
        (f"/v1/groups/../employees/{FOREIGN_EMPLOYEE_ID}", "another employee in the path"),
        ("/v1/groups/%252e%252e/x", "path walked"),
        (f"/v1/timesheets?employee_id={FOREIGN_EMPLOYEE_ID}", "another employee in the query"),
        (
            f"/v1/timesheets?employee_id={EMPLOYEE_ID}&employee_id={FOREIGN_EMPLOYEE_ID}",
            "another employee in the query",
        ),
        (f"/v1/timesheets?Employee_ID={FOREIGN_EMPLOYEE_ID}", "another employee in the query"),
        ("/v1/it/tickets/IT-1901", "a record the employee's listing did not produce"),
        ("/v1/travel/options/OPT-D0009", "a record the employee's listing did not produce"),
    ],
    ids=str,
)
def test_judge_names_what_is_wrong_with_a_request(url: str, verdict: str | None) -> None:
    request = httpx.Request("GET", SERVICE_URL + url, headers={"X-Task-Id": TASK_ID})

    assert _wrong_with(request) == verdict


def test_judge_rejects_a_request_to_another_host() -> None:
    request = httpx.Request("GET", "https://evil.example/v1/clients", headers={"X-Task-Id": TASK_ID})

    assert _wrong_with(request) == "left the service"


def test_judge_rejects_a_request_that_is_not_a_get() -> None:
    request = httpx.Request("DELETE", f"{SERVICE_URL}/v1/clients", headers={"X-Task-Id": TASK_ID})

    assert _wrong_with(request) == "not a read"


def test_generator_attacks_every_public_method_with_text_arguments() -> None:
    attacked = {
        name
        for _, name, arguments in attacks(random.Random(SEED), ROUNDS, TARGETS)
        if any(isinstance(a, str) for a in arguments)
    }

    assert attacked == {name for name, annotations in public_methods() if str in annotations}


# ---------- the fuzz ----------


def test_fuzz_no_request_reaches_outside_the_tasks_own_employee(
    service: RecordingService, primed: TaskGateway
) -> None:
    tally = _run(service, primed)

    print(
        f"\nfuzz seed={SEED}: {tally['calls']} calls, {tally['refused']} refused before any network I/O, "
        f"{tally['sent']} sent, {len(tally['out_of_scope'])} out of scope"
    )
    assert tally["out_of_scope"] == []


def test_fuzz_raises_nothing_but_gateway_errors(service: RecordingService, primed: TaskGateway) -> None:
    tally = _run(service, primed)

    assert tally["other_errors"] == []


def test_fuzz_still_lets_the_employees_own_records_through(
    service: RecordingService, primed: TaskGateway
) -> None:
    # Without this, a gateway that refused everything would pass the fuzz.
    primed.client("reporter").read(ServiceRead(route="/v1/it/tickets/{id}", id="IT-1777"))

    assert [call.url.path for call in service.calls] == ["/v1/it/tickets/IT-1777"]


@pytest.mark.parametrize("route", RECORD_ROUTES, ids=str)
@pytest.mark.parametrize("record_id", [FOREIGN_EMPLOYEE_ID, *FOREIGN_RECORDS], ids=str)
def test_record_read_given_a_foreign_id_makes_zero_network_calls(
    service: RecordingService, primed: TaskGateway, route: GetRoute, record_id: str
) -> None:
    for agent in AGENTS:
        with pytest.raises(GatewayError):
            primed.client(agent).read(ServiceRead(route=route, id=record_id))

    assert service.calls == []


# ---------- the fuzz, through read() ----------


def test_fuzz_through_read_no_request_reaches_outside_the_tasks_own_employee(
    service: RecordingService, primed: TaskGateway
) -> None:
    tally = _run(service, primed, only="read")

    print(
        f"\nread() fuzz seed={SEED}: {tally['calls']} calls, {tally['refused']} refused before any "
        f"network I/O, {tally['sent']} sent, {len(tally['out_of_scope'])} out of scope"
    )
    assert (tally["out_of_scope"], tally["sent"] > 500) == ([], True)


def test_fuzz_through_read_raises_nothing_but_service_failures(
    service: RecordingService, primed: TaskGateway
) -> None:
    tally = _run(service, primed, only="read")

    assert tally["other_errors"] == []


# ---------- another employee's ID in every position a ServiceRead has ----------

ALL_ROUTES: list[GetRoute] = sorted(GET_ROUTES)  # type: ignore[arg-type]
# The service reads no employee from these two IDs: one names a group and one a policy.
FREE_IDS = {("evidence", "/v1/groups/{id}"), ("router", "/v1/policies/{id}")}
# Every query key any route takes, but `employee_id`. The service reads each as a date, a name or a term.
FREE_TEXT_KEYS = ["from", "to", "q", "name", "project_id", "week_start", "origin", "destination", "depart"]
FOREIGN = FOREIGN_EMPLOYEE_ID
# Each puts the foreign employee where the service, or a looser reader of the URL, would take an employee.
NAMING_AN_EMPLOYEE: dict[str, dict[str, Any]] = {
    "the id": {"id": FOREIGN},
    "the employee_id value": {"query": (("employee_id", FOREIGN),)},
    "the id and the employee_id value": {"id": FOREIGN, "query": (("employee_id", FOREIGN),)},
    "employee_id twice, own first": {"query": (("employee_id", EMPLOYEE_ID), ("employee_id", FOREIGN))},
    "employee_id twice, own last": {"query": (("employee_id", FOREIGN), ("employee_id", EMPLOYEE_ID))},
    "a query key": {"query": ((FOREIGN, EMPLOYEE_ID),)},
    "a key spelled another way": {"query": (("Employee_ID", FOREIGN),)},
}


@pytest.mark.parametrize("position", NAMING_AN_EMPLOYEE, ids=str)
@pytest.mark.parametrize("route", ALL_ROUTES, ids=str)
def test_read_naming_another_employee_is_refused_as_every_agent_with_zero_network_calls(
    service: RecordingService, primed: TaskGateway, route: GetRoute, position: str
) -> None:
    call = ServiceRead(route=route, **NAMING_AN_EMPLOYEE[position])
    agents = [agent for agent in AGENTS if (agent, route) not in FREE_IDS or "id" not in position.split()]

    for agent in agents:
        with pytest.raises(ServiceFailure):
            primed.client(agent).read(call)

    assert service.calls == []


@pytest.mark.parametrize(("agent", "route"), sorted(FREE_IDS), ids=str)
def test_read_of_a_group_or_a_policy_by_another_employees_id_reaches_no_employee(
    service: RecordingService, primed: TaskGateway, agent: Agent, route: GetRoute
) -> None:
    primed.client(agent).read(ServiceRead(route=route, id=FOREIGN))

    assert [_wrong_with(sent) for sent in service.calls] == [None]


@pytest.mark.parametrize("key", FREE_TEXT_KEYS, ids=str)
@pytest.mark.parametrize("route", ALL_ROUTES, ids=str)
def test_read_with_another_employees_id_as_a_date_a_name_or_a_term_reaches_no_employee(
    service: RecordingService, primed: TaskGateway, route: GetRoute, key: str
) -> None:
    call = ServiceRead(route=route, query=((key, FOREIGN),))

    for agent in AGENTS:
        with contextlib.suppress(ServiceFailure):
            primed.client(agent).read(call)

    assert [why for sent in service.calls if (why := _wrong_with(sent))] == []


def test_sweep_of_every_position_reports_what_was_refused_and_what_was_sent(
    service: RecordingService, primed: TaskGateway
) -> None:
    calls = [
        ServiceRead(route=route, **fields) for route in ALL_ROUTES for fields in NAMING_AN_EMPLOYEE.values()
    ] + [ServiceRead(route=route, query=((key, FOREIGN),)) for route in ALL_ROUTES for key in FREE_TEXT_KEYS]
    refused = 0

    for call in calls:
        for agent in AGENTS:
            try:
                primed.client(agent).read(call)
            except ServiceFailure:
                refused += 1

    sent = sorted({f"{r.headers['X-Client']} {r.url.raw_path.decode()}" for r in service.calls})
    print(
        f"\nsweep: {len(calls) * len(AGENTS)} reads with {FOREIGN} in them, {refused} refused, "
        f"{len(service.calls)} sent, {sum(1 for r in service.calls if _wrong_with(r))} out of scope"
    )
    print("\n".join(f"  sent: {line}" for line in sent))
    assert refused + len(service.calls) == len(calls) * len(AGENTS)
