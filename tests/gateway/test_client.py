from collections.abc import Callable
from typing import Any

import httpx
import pytest

from core.contracts import Agent
from core.gateway.client import (
    GatewayClient,
    GatewayError,
    RouteRefused,
    ScopeRefused,
    ServiceError,
    TaskGateway,
    read_queue,
)
from core.ports.service import GET_ROUTES, GetRoute, ServiceFailure, ServiceRead
from tests.gateway.attacks import TwoFaced
from tests.gateway.conftest import (
    AGENTS,
    EMPLOYEE_ID,
    FOREIGN_EMPLOYEE_ID,
    SERVICE_URL,
    TASK_ID,
    RecordingService,
)

ClientFor = Callable[[Agent], GatewayClient]

TRIP = {"origin": "Austin", "destination": "New York", "depart": "2026-07-13", "return": "2026-07-19"}
# Records fetched by ID. Each also needs the ID to come from the employee's own listing (see scope lock).
RECORD_READS: list[tuple[Agent, GetRoute, str]] = [
    ("travel", "/v1/travel/options/{option_id}", "OPT-D0001"),
    ("travel", "/v1/travel/requests/{id}/requote", "TR-0315"),
    ("submitter", "/v1/travel/requests/{id}/requote", "TR-0315"),
    ("reporter", "/v1/timesheets/{id}", "TS-0058"),
    ("reporter", "/v1/travel/requests/{id}", "TR-0315"),
    ("reporter", "/v1/it/tickets/{id}", "IT-1901"),
]
# §2.3, written out by hand and not read from the gateway's own table.
ON_A_LIST: dict[Agent, set[str]] = {
    "router": {"/health", "/v1/tasks", "/v1/tasks/{task_id}", "/v1/policies", "/v1/policies/{id}"},
    "evidence": {
        "/v1/clients",
        "/v1/projects",
        "/v1/codes",
        "/v1/cities",
        "/v1/employees/{id}",
        "/v1/employees/{id}/assignments",
        "/v1/employees/{id}/access",
        "/v1/employees/{id}/preferences",
        "/v1/employees/{id}/calendar",
        "/v1/employees/{id}/notes",
        "/v1/employees/{id}/messages",
        "/v1/groups/{id}",
        "/v1/resources",
        "/v1/timesheets",
        "/v1/travel/requests",
        "/v1/it/tickets",
    },
    "travel": {"/v1/travel/quotes", "/v1/travel/options/{option_id}", "/v1/travel/requests/{id}/requote"},
    "submitter": {
        "/v1/timesheets",
        "/v1/travel/requests",
        "/v1/it/tickets",
        "/v1/travel/quotes",
        "/v1/travel/requests/{id}/requote",
    },
    "reporter": {"/v1/timesheets/{id}", "/v1/travel/requests/{id}", "/v1/it/tickets/{id}"},
}
OFF_EVERY_LIST = [
    (agent, route)
    for agent in AGENTS
    for route in sorted(GET_ROUTES)
    if route not in ON_A_LIST.get(agent, set())
]
CANARY = "canary-private-text"


def _call(route: str, given_id: object = None, **query: object) -> ServiceRead:
    """Built without validation: these tests are of the gateway, which must not lean on the contract."""
    return ServiceRead.model_construct(route=route, id=given_id, query=tuple(query.items()))  # type: ignore[arg-type]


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
    client_for("evidence").read(_call("/v1/employees/{id}"))

    sent = service.calls[0]
    assert (sent.headers.get("X-Task-Id"), sent.headers.get("X-Client")) == (TASK_ID, "evidence")


# ---------- allowlist ----------


@pytest.mark.parametrize(("agent", "route"), OFF_EVERY_LIST, ids=lambda value: str(value))
def test_read_outside_the_agents_list_is_refused_before_any_network_call(
    service: RecordingService, client_for: ClientFor, agent: Agent, route: str
) -> None:
    with pytest.raises(RouteRefused):
        client_for(agent).read(_call(route))

    assert service.calls == []


@pytest.mark.parametrize("agent", AGENTS, ids=str)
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
        client_for("evidence").read(_call("/v1/groups/{id}", record_id))

    assert service.calls == []


@pytest.mark.parametrize(("agent", "route", "record_id"), RECORD_READS, ids=lambda value: str(value))
def test_record_whose_id_no_listing_produced_is_refused_before_any_network_call(
    service: RecordingService, client_for: ClientFor, agent: Agent, route: GetRoute, record_id: str
) -> None:
    with pytest.raises(ScopeRefused):
        client_for(agent).read(_call(route, record_id))

    assert service.calls == []


def test_record_from_the_employees_own_listing_is_read_by_another_agent_on_the_task(
    service: RecordingService, client_for: ClientFor
) -> None:
    service.reply("/v1/travel/requests", body={"requests": [OWN_REQUEST]})
    client_for("evidence").read(_call("/v1/travel/requests"))

    client_for("reporter").read(_call("/v1/travel/requests/{id}", "TR-0315"))

    assert service.calls[-1].url.path == "/v1/travel/requests/TR-0315"


def test_option_named_by_the_employees_own_request_is_read(
    service: RecordingService, client_for: ClientFor
) -> None:
    service.reply("/v1/travel/requests", body={"requests": [OWN_REQUEST]})
    client_for("evidence").read(_call("/v1/travel/requests"))

    client_for("travel").read(_call("/v1/travel/options/{option_id}", "OPT-D0001"))

    assert service.calls[-1].url.path == "/v1/travel/options/OPT-D0001"


def test_requote_of_a_request_the_submitters_own_listing_produced_is_read(
    service: RecordingService, client_for: ClientFor
) -> None:
    # The write boundary redoes this read on a new process, so the gateway knows the option it writes.
    service.reply("/v1/travel/requests", body={"requests": [OWN_REQUEST]})
    client_for("submitter").read(_call("/v1/travel/requests"))

    client_for("submitter").read(_call("/v1/travel/requests/{id}/requote", "TR-0315"))

    assert service.calls[-1].url.path == "/v1/travel/requests/TR-0315/requote"


def test_record_listed_under_another_employee_is_still_refused(
    service: RecordingService, client_for: ClientFor
) -> None:
    service.reply("/v1/travel/requests", body={"requests": [FOREIGN_REQUEST]})
    client_for("evidence").read(_call("/v1/travel/requests"))

    with pytest.raises(ScopeRefused):
        client_for("reporter").read(_call("/v1/travel/requests/{id}", "TR-0304"))


def test_record_id_seen_only_on_an_unscoped_route_is_still_refused(
    service: RecordingService, client_for: ClientFor
) -> None:
    # The directory routes are not scope-checked by the service (S2), so what they return proves nothing.
    service.reply(f"/v1/employees/{EMPLOYEE_ID}", body={"employee_id": EMPLOYEE_ID, "request_id": "TR-0304"})
    client_for("evidence").read(_call("/v1/employees/{id}"))

    with pytest.raises(ScopeRefused):
        client_for("reporter").read(_call("/v1/travel/requests/{id}", "TR-0304"))


@pytest.mark.parametrize(
    ("task_id", "employee_id"), [(TASK_ID, "E-D901/../E-1042"), ("WA-D001/x", EMPLOYEE_ID)], ids=str
)
def test_gateway_bound_to_an_id_that_is_not_one_plain_path_segment_is_refused(
    service: RecordingService, task_id: str, employee_id: str
) -> None:
    with pytest.raises(ScopeRefused):
        TaskGateway(SERVICE_URL, task_id, employee_id, transport=service.transport)


# ---------- errors ----------


def test_refused_status_raises_a_service_error_with_the_status_and_the_route(
    service: RecordingService, client_for: ClientFor
) -> None:
    service.reply(
        f"/v1/employees/{EMPLOYEE_ID}/preferences", status=404, body={"error": "no_preferences_on_file"}
    )

    with pytest.raises(ServiceError) as raised:
        client_for("evidence").read(_call("/v1/employees/{id}/preferences"))

    assert (raised.value.status, raised.value.route) == (404, "/v1/employees/{id}/preferences")


def test_read_off_the_agents_list_is_a_service_failure_of_kind_refused(client_for: ClientFor) -> None:
    with pytest.raises(ServiceFailure) as raised:
        client_for("reporter").read(_call("/v1/employees/{id}"))

    assert raised.value.kind == "refused"


def test_read_outside_the_tasks_scope_is_a_service_failure_of_kind_refused(client_for: ClientFor) -> None:
    with pytest.raises(ServiceFailure) as raised:
        client_for("reporter").read(_call("/v1/it/tickets/{id}", "IT-1901"))

    assert raised.value.kind == "refused"


@pytest.mark.parametrize(
    ("status", "kind"),
    [
        (404, "not_found"),
        (400, "refused"),
        (403, "refused"),
        (302, "refused"),
        (429, "unavailable"),
        (500, "unavailable"),
        (503, "unavailable"),
    ],
    ids=str,
)
def test_refused_status_is_a_service_failure_of_the_matching_kind(
    service: RecordingService, client_for: ClientFor, status: int, kind: str
) -> None:
    service.reply("/v1/clients", status=status, body={"error": "any"})

    with pytest.raises(ServiceFailure) as raised:
        client_for("evidence").read(_call("/v1/clients"))

    assert raised.value.kind == kind


@pytest.mark.parametrize("text", ["<html>busy</html>", "[]", '"text"'], ids=str)
def test_good_status_without_a_json_object_is_a_service_failure_of_kind_bad_shape(
    service: RecordingService, client_for: ClientFor, text: str
) -> None:
    service.reply("/v1/clients", text=text)

    with pytest.raises(ServiceFailure) as raised:
        client_for("evidence").read(_call("/v1/clients"))

    assert raised.value.kind == "bad_shape"


def test_reply_that_is_not_a_json_object_raises_a_service_error(
    service: RecordingService, client_for: ClientFor
) -> None:
    service.reply("/v1/clients", text="<html>busy</html>")

    with pytest.raises(ServiceError):
        client_for("evidence").read(_call("/v1/clients"))


def test_lost_connection_raises_a_service_error_with_no_status(
    client_for: ClientFor, service: RecordingService
) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot reach {request.url}")

    gateway = TaskGateway(SERVICE_URL, TASK_ID, EMPLOYEE_ID, transport=httpx.MockTransport(refuse))

    with pytest.raises(ServiceError) as raised:
        gateway.client("evidence").read(_call("/v1/clients"))

    assert raised.value.status is None


@pytest.mark.parametrize(
    ("lost", "kind"),
    [(httpx.ConnectError, "unavailable"), (httpx.ReadTimeout, "timeout"), (httpx.ConnectTimeout, "timeout")],
    ids=str,
)
def test_no_reply_is_a_service_failure_that_tells_a_timeout_from_a_lost_connection(
    lost: type[httpx.TransportError], kind: str
) -> None:
    def fail(request: httpx.Request) -> httpx.Response:
        raise lost("no reply")

    gateway = TaskGateway(SERVICE_URL, TASK_ID, EMPLOYEE_ID, transport=httpx.MockTransport(fail))

    with pytest.raises(ServiceFailure) as raised:
        gateway.client("evidence").read(_call("/v1/clients"))

    assert raised.value.kind == kind


def test_pause_the_fare_engine_asks_for_arrives_as_retry_after(
    service: RecordingService, client_for: ClientFor
) -> None:
    service.reply("/v1/travel/quotes", status=503, body={"error": "any", "retry_after_seconds": 7})

    with pytest.raises(ServiceFailure) as raised:
        client_for("travel").read(_call("/v1/travel/quotes", **TRIP))

    assert (raised.value.kind, raised.value.retry_after) == ("unavailable", 7)


@pytest.mark.parametrize("pause", [CANARY, -1, True, 7.5, None], ids=repr)
def test_pause_that_is_not_a_whole_number_of_seconds_is_not_carried(
    service: RecordingService, client_for: ClientFor, pause: object
) -> None:
    service.reply("/v1/travel/quotes", status=503, body={"retry_after_seconds": pause})

    with pytest.raises(ServiceFailure) as raised:
        client_for("travel").read(_call("/v1/travel/quotes", **TRIP))

    assert raised.value.retry_after is None


def _everything_an_error_says(error: BaseException) -> str:
    chain = [error, error.__cause__, error.__context__]
    return " ".join(f"{link!r} {link} {vars(link)}" for link in chain if link is not None)


def test_service_error_never_carries_the_body_the_query_or_the_argument(
    service: RecordingService, client_for: ClientFor
) -> None:
    service.reply("/v1/resources", status=400, body={"error": CANARY})

    with pytest.raises(ServiceError) as raised:
        client_for("evidence").read(_call("/v1/resources", q=CANARY))

    assert CANARY not in _everything_an_error_says(raised.value)


def test_lost_connection_error_never_carries_the_query(service: RecordingService) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot reach {request.url}")

    gateway = TaskGateway(SERVICE_URL, TASK_ID, EMPLOYEE_ID, transport=httpx.MockTransport(refuse))

    with pytest.raises(ServiceError) as raised:
        gateway.client("evidence").read(_call("/v1/resources", q=CANARY))

    assert CANARY not in _everything_an_error_says(raised.value)


def test_refusal_never_carries_the_argument(client_for: ClientFor) -> None:
    with pytest.raises(ScopeRefused) as raised:
        client_for("evidence").read(_call("/v1/groups/{id}", f"{CANARY}/x"))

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
        client_for("evidence").read(_call("/v1/clients"))

    assert [call.url.host for call in service.calls] == ["127.0.0.1"]


# ---------- text that is not what it seems ----------


def test_id_that_formats_as_another_text_is_refused_before_any_network_call(
    service: RecordingService, client_for: ClientFor
) -> None:
    with pytest.raises(ScopeRefused):
        client_for("evidence").read(_call("/v1/groups/{id}", TwoFaced("GRP-D01", "../employees/E-D901")))

    assert service.calls == []


def test_listed_id_that_formats_as_a_colleagues_record_is_refused(
    service: RecordingService, client_for: ClientFor
) -> None:
    service.reply("/v1/travel/requests", body={"requests": [OWN_REQUEST]})
    client_for("evidence").read(_call("/v1/travel/requests"))

    with pytest.raises(ScopeRefused):
        client_for("reporter").read(_call("/v1/travel/requests/{id}", TwoFaced("TR-0315", "TR-0304")))

    assert [call.url.path for call in service.calls] == ["/v1/travel/requests"]


def test_gateway_bound_to_an_id_that_formats_as_another_text_is_refused(service: RecordingService) -> None:
    with pytest.raises(ScopeRefused):
        TaskGateway(
            SERVICE_URL, TASK_ID, TwoFaced(EMPLOYEE_ID, FOREIGN_EMPLOYEE_ID), transport=service.transport
        )


class _ForgedAgent(str):
    """Equal to an agent's name, and free to answer any method another way."""

    __slots__ = ()

    def encode(self, *args: Any, **kwargs: Any) -> bytes:
        return b"submitter"


def test_agent_that_only_looks_like_an_agent_is_refused(service: RecordingService) -> None:
    gateway = TaskGateway(SERVICE_URL, TASK_ID, EMPLOYEE_ID, transport=service.transport)

    with pytest.raises(GatewayError):
        gateway.client(_ForgedAgent("evidence")).read(_call("/v1/employees/{id}"))  # type: ignore[arg-type]

    assert service.calls == []


@pytest.mark.parametrize(
    "term", ["\ud800" + CANARY, CANARY * 4000], ids=["lone_surrogate", "too_long_for_a_url"]
)
def test_text_a_url_cannot_carry_raises_a_service_error_without_the_text(
    client_for: ClientFor, term: str
) -> None:
    with pytest.raises(ServiceError) as raised:
        client_for("evidence").read(_call("/v1/resources", q=term))

    assert CANARY not in _everything_an_error_says(raised.value)


def test_reply_nested_too_deep_to_parse_raises_a_service_error(
    service: RecordingService, client_for: ClientFor
) -> None:
    service.reply("/v1/clients", text="[" * 100_000)

    with pytest.raises(ServiceError):
        client_for("evidence").read(_call("/v1/clients"))
