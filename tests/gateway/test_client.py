from collections.abc import Callable
from datetime import date
from typing import Any

import httpx
import pytest

from core.gateway.client import (
    Agent,
    GatewayClient,
    GatewayError,
    RouteRefused,
    ScopeRefused,
    ServiceError,
    TaskGateway,
    read_queue,
)
from tests.gateway.attacks import TwoFaced
from tests.gateway.conftest import EMPLOYEE_ID, FOREIGN_EMPLOYEE_ID, SERVICE_URL, TASK_ID, RecordingService

ClientFor = Callable[[Agent], GatewayClient]

MONDAY, SUNDAY = date(2026, 7, 13), date(2026, 7, 19)
WINDOW = {"from": "2026-07-13", "to": "2026-07-19"}
OWN = {"employee_id": EMPLOYEE_ID}
# (agent, method, arguments, path the service must see, query the service must see). From §2.3.
READS: list[tuple[Agent, str, tuple[Any, ...], str, dict[str, str]]] = [
    (Agent.ROUTER, "health", (), "/health", {}),
    (Agent.ROUTER, "task", (), f"/v1/tasks/{TASK_ID}", {}),
    (Agent.ROUTER, "policies", (), "/v1/policies", {}),
    (Agent.ROUTER, "policy", ("AQ-EXPENSE-2026",), "/v1/policies/AQ-EXPENSE-2026", {}),
    (Agent.EVIDENCE, "clients", (), "/v1/clients", {}),
    (Agent.EVIDENCE, "projects", (), "/v1/projects", {}),
    (Agent.EVIDENCE, "codes", (), "/v1/codes", {}),
    (Agent.EVIDENCE, "cities", (), "/v1/cities", {}),
    (Agent.EVIDENCE, "employee", (), f"/v1/employees/{EMPLOYEE_ID}", {}),
    (Agent.EVIDENCE, "assignments", (), f"/v1/employees/{EMPLOYEE_ID}/assignments", {}),
    (Agent.EVIDENCE, "access", (), f"/v1/employees/{EMPLOYEE_ID}/access", {}),
    (Agent.EVIDENCE, "group", ("GRP-D01",), "/v1/groups/GRP-D01", {}),
    (Agent.EVIDENCE, "search_resources", ("ledger",), "/v1/resources", {"q": "ledger"}),
    (Agent.EVIDENCE, "preferences", (), f"/v1/employees/{EMPLOYEE_ID}/preferences", {}),
    (Agent.EVIDENCE, "calendar", (MONDAY, SUNDAY), f"/v1/employees/{EMPLOYEE_ID}/calendar", WINDOW),
    (Agent.EVIDENCE, "notes", (MONDAY, SUNDAY), f"/v1/employees/{EMPLOYEE_ID}/notes", WINDOW),
    (Agent.EVIDENCE, "messages", (MONDAY, SUNDAY), f"/v1/employees/{EMPLOYEE_ID}/messages", WINDOW),
    (Agent.EVIDENCE, "timesheets", (), "/v1/timesheets", OWN),
    (Agent.EVIDENCE, "travel_requests", (), "/v1/travel/requests", OWN),
    (Agent.EVIDENCE, "tickets", (), "/v1/it/tickets", OWN),
    (
        Agent.TRAVEL,
        "quotes",
        ("Austin", "New York", MONDAY, SUNDAY),
        "/v1/travel/quotes",
        {
            "origin": "Austin",
            "destination": "New York",
            "depart": "2026-07-13",
            "return": "2026-07-19",
            **OWN,
        },
    ),
    (Agent.SUBMITTER, "timesheets", (), "/v1/timesheets", OWN),
    (Agent.SUBMITTER, "travel_requests", (), "/v1/travel/requests", OWN),
    (Agent.SUBMITTER, "tickets", (), "/v1/it/tickets", OWN),
]
# Records fetched by ID. Each also needs the ID to come from the employee's own listing (see scope lock).
RECORD_READS = [
    (Agent.TRAVEL, "option", "OPT-D0001"),
    (Agent.TRAVEL, "requote", "TR-0315"),
    (Agent.REPORTER, "timesheet", "TS-0058"),
    (Agent.REPORTER, "travel_request", "TR-0315"),
    (Agent.REPORTER, "ticket", "IT-1901"),
]
ARGUMENTS: dict[str, tuple[Any, ...]] = {read[1]: read[2] for read in READS} | {
    method: (record_id,) for _, method, record_id in RECORD_READS
}
ON_A_LIST = {(read[0], read[1]) for read in READS} | {(agent, method) for agent, method, _ in RECORD_READS}
OFF_EVERY_LIST = [
    (agent, method) for agent in Agent for method in ARGUMENTS if (agent, method) not in ON_A_LIST
]


def _read_id(read: tuple[Agent, str, tuple[Any, ...], str, dict[str, str]]) -> str:
    return f"{read[0].value}.{read[1]}"


# ---------- read_queue ----------


def test_read_queue_sends_the_router_name_and_no_task_id(service: RecordingService) -> None:
    read_queue(SERVICE_URL, transport=service.transport)

    sent = service.calls[0]
    assert (sent.method, sent.url.path, sent.headers.get("X-Client"), "X-Task-Id" in sent.headers) == (
        "GET",
        "/v1/tasks",
        "router",
        False,
    )


# ---------- headers ----------


def test_bound_call_carries_the_task_id_and_the_agent_name(
    service: RecordingService, client_for: ClientFor
) -> None:
    client_for(Agent.EVIDENCE).employee()

    sent = service.calls[0]
    assert (sent.headers.get("X-Task-Id"), sent.headers.get("X-Client")) == (TASK_ID, "evidence")


# ---------- routes ----------


@pytest.mark.parametrize("read", READS, ids=_read_id)
def test_read_asks_for_its_route_with_the_bound_employee(
    service: RecordingService,
    client_for: ClientFor,
    read: tuple[Agent, str, tuple[Any, ...], str, dict[str, str]],
) -> None:
    agent, method, arguments, path, query = read

    getattr(client_for(agent), method)(*arguments)

    assert [(sent.method, sent.url.path, dict(sent.url.params)) for sent in service.calls] == [
        ("GET", path, query)
    ]


# ---------- allowlist ----------


@pytest.mark.parametrize(("agent", "method"), OFF_EVERY_LIST, ids=lambda value: str(value))
def test_read_outside_the_agents_list_is_refused_before_any_network_call(
    service: RecordingService, client_for: ClientFor, agent: Agent, method: str
) -> None:
    with pytest.raises(RouteRefused):
        getattr(client_for(agent), method)(*ARGUMENTS[method])

    assert service.calls == []


@pytest.mark.parametrize("agent", list(Agent), ids=str)
def test_post_is_refused_for_every_agent_before_any_network_call(
    service: RecordingService, client_for: ClientFor, agent: Agent
) -> None:
    with pytest.raises(RouteRefused):
        client_for(agent).post("/v1/confirmations", {"draft": {}})

    assert service.calls == []


# ---------- scope lock ----------

OWN_REQUEST = {"request_id": "TR-0315", "employee_id": EMPLOYEE_ID, "option_id": "OPT-D0001"}
FOREIGN_REQUEST = {"request_id": "TR-0304", "employee_id": FOREIGN_EMPLOYEE_ID, "option_id": "OPT-D0009"}
NOT_ONE_SEGMENT = [
    "../employees/E-D901",
    "GRP-D01/../../employees/E-D901",
    "GRP-D01?employee_id=E-D901",
    "%45-D901",
    "",
    ".",
    "..",
    ".hidden",
]


@pytest.mark.parametrize("record_id", NOT_ONE_SEGMENT, ids=repr)
def test_id_that_is_not_one_plain_path_segment_is_refused_before_any_network_call(
    service: RecordingService, client_for: ClientFor, record_id: str
) -> None:
    with pytest.raises(ScopeRefused):
        client_for(Agent.EVIDENCE).group(record_id)

    assert service.calls == []


@pytest.mark.parametrize(("agent", "method", "record_id"), RECORD_READS, ids=lambda value: str(value))
def test_record_whose_id_no_listing_produced_is_refused_before_any_network_call(
    service: RecordingService, client_for: ClientFor, agent: Agent, method: str, record_id: str
) -> None:
    with pytest.raises(ScopeRefused):
        getattr(client_for(agent), method)(record_id)

    assert service.calls == []


def test_record_from_the_employees_own_listing_is_read_by_another_agent_on_the_task(
    service: RecordingService, client_for: ClientFor
) -> None:
    service.reply("/v1/travel/requests", body={"requests": [OWN_REQUEST]})
    client_for(Agent.EVIDENCE).travel_requests()

    client_for(Agent.REPORTER).travel_request("TR-0315")

    assert service.calls[-1].url.path == "/v1/travel/requests/TR-0315"


def test_option_named_by_the_employees_own_request_is_read(
    service: RecordingService, client_for: ClientFor
) -> None:
    service.reply("/v1/travel/requests", body={"requests": [OWN_REQUEST]})
    client_for(Agent.EVIDENCE).travel_requests()

    client_for(Agent.TRAVEL).option("OPT-D0001")

    assert service.calls[-1].url.path == "/v1/travel/options/OPT-D0001"


def test_record_listed_under_another_employee_is_still_refused(
    service: RecordingService, client_for: ClientFor
) -> None:
    service.reply("/v1/travel/requests", body={"requests": [FOREIGN_REQUEST]})
    client_for(Agent.EVIDENCE).travel_requests()

    with pytest.raises(ScopeRefused):
        client_for(Agent.REPORTER).travel_request("TR-0304")


def test_record_id_seen_only_on_an_unscoped_route_is_still_refused(
    service: RecordingService, client_for: ClientFor
) -> None:
    # The directory routes are not scope-checked by the service (S2), so what they return proves nothing.
    service.reply(f"/v1/employees/{EMPLOYEE_ID}", body={"employee_id": EMPLOYEE_ID, "request_id": "TR-0304"})
    client_for(Agent.EVIDENCE).employee()

    with pytest.raises(ScopeRefused):
        client_for(Agent.REPORTER).travel_request("TR-0304")


@pytest.mark.parametrize(
    ("task_id", "employee_id"), [(TASK_ID, "E-D901/../E-1042"), ("WA-D001/x", EMPLOYEE_ID)], ids=str
)
def test_gateway_bound_to_an_id_that_is_not_one_plain_path_segment_is_refused(
    service: RecordingService, task_id: str, employee_id: str
) -> None:
    with pytest.raises(ScopeRefused):
        TaskGateway(SERVICE_URL, task_id, employee_id, transport=service.transport)


# ---------- errors ----------

CANARY = "canary-private-text"


def test_refused_status_raises_a_service_error_with_the_status_and_the_route(
    service: RecordingService, client_for: ClientFor
) -> None:
    service.reply(
        f"/v1/employees/{EMPLOYEE_ID}/preferences", status=404, body={"error": "no_preferences_on_file"}
    )

    with pytest.raises(ServiceError) as raised:
        client_for(Agent.EVIDENCE).preferences()

    assert (raised.value.status, raised.value.route.value) == (404, "/v1/employees/{employee_id}/preferences")


def test_reply_that_is_not_a_json_object_raises_a_service_error(
    service: RecordingService, client_for: ClientFor
) -> None:
    service.reply("/v1/clients", text="<html>busy</html>")

    with pytest.raises(ServiceError):
        client_for(Agent.EVIDENCE).clients()


def test_lost_connection_raises_a_service_error_with_no_status(
    client_for: ClientFor, service: RecordingService
) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot reach {request.url}")

    gateway = TaskGateway(SERVICE_URL, TASK_ID, EMPLOYEE_ID, transport=httpx.MockTransport(refuse))

    with pytest.raises(ServiceError) as raised:
        gateway.client(Agent.EVIDENCE).clients()

    assert raised.value.status is None


def _everything_an_error_says(error: BaseException) -> str:
    chain = [error, error.__cause__, error.__context__]
    return " ".join(f"{link!r} {link} {vars(link)}" for link in chain if link is not None)


def test_service_error_never_carries_the_body_the_query_or_the_argument(
    service: RecordingService, client_for: ClientFor
) -> None:
    service.reply("/v1/resources", status=400, body={"error": CANARY})

    with pytest.raises(ServiceError) as raised:
        client_for(Agent.EVIDENCE).search_resources(CANARY)

    assert CANARY not in _everything_an_error_says(raised.value)


def test_lost_connection_error_never_carries_the_query(service: RecordingService) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot reach {request.url}")

    gateway = TaskGateway(SERVICE_URL, TASK_ID, EMPLOYEE_ID, transport=httpx.MockTransport(refuse))

    with pytest.raises(ServiceError) as raised:
        gateway.client(Agent.EVIDENCE).search_resources(CANARY)

    assert CANARY not in _everything_an_error_says(raised.value)


def test_refusal_never_carries_the_argument(client_for: ClientFor) -> None:
    with pytest.raises(ScopeRefused) as raised:
        client_for(Agent.EVIDENCE).group(f"{CANARY}/x")

    assert CANARY not in _everything_an_error_says(raised.value)


def test_read_queue_refused_status_raises_a_service_error(service: RecordingService) -> None:
    service.reply("/v1/tasks", status=503, body={"error": CANARY})

    with pytest.raises(ServiceError) as raised:
        read_queue(SERVICE_URL, transport=service.transport)

    assert (raised.value.status, CANARY in _everything_an_error_says(raised.value)) == (503, False)


def test_redirect_to_another_host_is_not_followed(service: RecordingService, client_for: ClientFor) -> None:
    service.replies["/v1/clients"] = httpx.Response(
        302, headers={"Location": "https://elsewhere.example/v1/clients"}
    )

    with pytest.raises(ServiceError):
        client_for(Agent.EVIDENCE).clients()

    assert [call.url.host for call in service.calls] == ["127.0.0.1"]


# ---------- text that is not what it seems ----------


def test_id_that_formats_as_another_text_is_refused_before_any_network_call(
    service: RecordingService, client_for: ClientFor
) -> None:
    with pytest.raises(ScopeRefused):
        client_for(Agent.EVIDENCE).group(TwoFaced("GRP-D01", "../employees/E-D901"))

    assert service.calls == []


def test_listed_id_that_formats_as_a_colleagues_record_is_refused(
    service: RecordingService, client_for: ClientFor
) -> None:
    service.reply("/v1/travel/requests", body={"requests": [OWN_REQUEST]})
    client_for(Agent.EVIDENCE).travel_requests()

    with pytest.raises(ScopeRefused):
        client_for(Agent.REPORTER).travel_request(TwoFaced("TR-0315", "TR-0304"))

    assert [call.url.path for call in service.calls] == ["/v1/travel/requests"]


def test_gateway_bound_to_an_id_that_formats_as_another_text_is_refused(service: RecordingService) -> None:
    with pytest.raises(ScopeRefused):
        TaskGateway(
            SERVICE_URL, TASK_ID, TwoFaced(EMPLOYEE_ID, FOREIGN_EMPLOYEE_ID), transport=service.transport
        )


class _ForgedAgent(str):
    __slots__ = ()
    value = "submitter"


def test_agent_that_only_looks_like_an_agent_is_refused(service: RecordingService) -> None:
    gateway = TaskGateway(SERVICE_URL, TASK_ID, EMPLOYEE_ID, transport=service.transport)

    with pytest.raises(GatewayError):
        gateway.client(_ForgedAgent("evidence")).employee()  # type: ignore[arg-type]

    assert service.calls == []


@pytest.mark.parametrize(
    "term", ["\ud800" + CANARY, CANARY * 4000], ids=["lone_surrogate", "too_long_for_a_url"]
)
def test_text_a_url_cannot_carry_raises_a_service_error_without_the_text(
    client_for: ClientFor, term: str
) -> None:
    with pytest.raises(ServiceError) as raised:
        client_for(Agent.EVIDENCE).search_resources(term)

    assert CANARY not in _everything_an_error_says(raised.value)


def test_reply_nested_too_deep_to_parse_raises_a_service_error(
    service: RecordingService, client_for: ClientFor
) -> None:
    service.reply("/v1/clients", text="[" * 100_000)

    with pytest.raises(ServiceError):
        client_for(Agent.EVIDENCE).clients()
