"""The gateway as a ServiceReader (core/ports/service.py): one task, one employee, one agent."""

from collections.abc import Callable

import httpx
import pytest

from core.contracts import Agent
from core.gateway.client import GatewayClient, RouteRefused, ScopeRefused, TaskGateway
from core.ports.service import GET_ROUTES, GetRoute, ServiceFailure, ServiceRead, ServiceReader
from tests.gateway.conftest import (
    AGENTS,
    EMPLOYEE_ID,
    FOREIGN_EMPLOYEE_ID,
    SERVICE_URL,
    TASK_ID,
    RecordingService,
)

ClientFor = Callable[[Agent], GatewayClient]
Query = tuple[tuple[str, str], ...]

WEEK: Query = (("from", "2026-07-13"), ("to", "2026-07-19"))
TRIP: Query = (
    ("origin", "Austin"),
    ("destination", "New York"),
    ("depart", "2026-07-13"),
    ("return", "2026-07-19"),
)
OWN = {"employee_id": EMPLOYEE_ID}
CANARY = "canary-private-text"
OWN_PATH = f"/v1/employees/{EMPLOYEE_ID}"
EMPLOYEE_ROUTES = sorted(route for route in GET_ROUTES if route.startswith("/v1/employees/{id}"))
# (agent, route, id, query, path the service must see, query the service must see). From §2.3.
READS: list[tuple[Agent, GetRoute, str | None, Query, str, dict[str, str]]] = [
    ("router", "/health", None, (), "/health", {}),
    ("router", "/v1/tasks/{task_id}", None, (), f"/v1/tasks/{TASK_ID}", {}),
    ("router", "/v1/tasks/{task_id}", TASK_ID, (), f"/v1/tasks/{TASK_ID}", {}),
    ("router", "/v1/policies", None, (), "/v1/policies", {}),
    ("router", "/v1/policies/{id}", "AQ-EXPENSE-2026", (), "/v1/policies/AQ-EXPENSE-2026", {}),
    ("evidence", "/v1/clients", None, (), "/v1/clients", {}),
    ("evidence", "/v1/projects", None, (("q", "ledger"),), "/v1/projects", {"q": "ledger"}),
    ("evidence", "/v1/codes", None, (("project_id", "P-1"),), "/v1/codes", {"project_id": "P-1"}),
    ("evidence", "/v1/cities", None, (("name", "Austin"),), "/v1/cities", {"name": "Austin"}),
    ("evidence", "/v1/employees/{id}", None, (), OWN_PATH, {}),
    ("evidence", "/v1/employees/{id}", EMPLOYEE_ID, (), OWN_PATH, {}),
    ("evidence", "/v1/employees/{id}/assignments", EMPLOYEE_ID, (), f"{OWN_PATH}/assignments", {}),
    ("evidence", "/v1/employees/{id}/access", EMPLOYEE_ID, (), f"{OWN_PATH}/access", {}),
    ("evidence", "/v1/employees/{id}/preferences", EMPLOYEE_ID, (), f"{OWN_PATH}/preferences", {}),
    ("evidence", "/v1/employees/{id}/calendar", EMPLOYEE_ID, WEEK, f"{OWN_PATH}/calendar", dict(WEEK)),
    ("evidence", "/v1/employees/{id}/notes", EMPLOYEE_ID, WEEK, f"{OWN_PATH}/notes", dict(WEEK)),
    ("evidence", "/v1/employees/{id}/messages", None, WEEK, f"{OWN_PATH}/messages", dict(WEEK)),
    ("evidence", "/v1/groups/{id}", "GRP-D01", (), "/v1/groups/GRP-D01", {}),
    ("evidence", "/v1/resources", None, (("q", "ledger"),), "/v1/resources", {"q": "ledger"}),
    ("evidence", "/v1/timesheets", None, (), "/v1/timesheets", OWN),
    (
        "evidence",
        "/v1/timesheets",
        None,
        (("employee_id", EMPLOYEE_ID), ("week_start", "2026-07-13")),
        "/v1/timesheets",
        {**OWN, "week_start": "2026-07-13"},
    ),
    ("evidence", "/v1/travel/requests", None, (), "/v1/travel/requests", OWN),
    ("evidence", "/v1/it/tickets", None, (), "/v1/it/tickets", OWN),
    ("travel", "/v1/travel/quotes", None, TRIP, "/v1/travel/quotes", {**dict(TRIP), **OWN}),
    ("submitter", "/v1/timesheets", None, (), "/v1/timesheets", OWN),
    ("submitter", "/v1/travel/requests", None, (), "/v1/travel/requests", OWN),
    ("submitter", "/v1/it/tickets", None, (("employee_id", EMPLOYEE_ID),), "/v1/it/tickets", OWN),
    ("submitter", "/v1/travel/quotes", None, TRIP, "/v1/travel/quotes", {**dict(TRIP), **OWN}),
]


def _read_id(read: tuple[Agent, GetRoute, str | None, Query, str, dict[str, str]]) -> str:
    return f"{read[0]} {read[1]} id={read[2]} {len(read[3])} query pairs"


# ---------- the port ----------


def test_gateway_client_is_accepted_wherever_a_service_reader_is_asked_for(client_for: ClientFor) -> None:
    # The type checker proves this line. Break the signature of read() and `uv run mypy` fails here.
    reader: ServiceReader = client_for("evidence")

    assert reader.read(ServiceRead(route="/v1/clients")) == {}


# ---------- routes ----------


@pytest.mark.parametrize("read", READS, ids=_read_id)
def test_read_asks_for_its_route_with_the_bound_task_and_employee(
    service: RecordingService,
    client_for: ClientFor,
    read: tuple[Agent, GetRoute, str | None, Query, str, dict[str, str]],
) -> None:
    agent, route, given_id, query, path, sent_query = read

    client_for(agent).read(ServiceRead(route=route, id=given_id, query=query))

    assert [(sent.method, sent.url.path, dict(sent.url.params)) for sent in service.calls] == [
        ("GET", path, sent_query)
    ]


# ---------- scope lock: the id ----------


@pytest.mark.parametrize("route", EMPLOYEE_ROUTES, ids=str)
def test_read_of_an_employee_route_naming_another_employee_is_refused_before_any_network_call(
    service: RecordingService, client_for: ClientFor, route: GetRoute
) -> None:
    with pytest.raises(ScopeRefused):
        client_for("evidence").read(ServiceRead(route=route, id=FOREIGN_EMPLOYEE_ID))

    assert service.calls == []


def test_read_of_the_task_route_naming_another_task_is_refused_before_any_network_call(
    service: RecordingService, client_for: ClientFor
) -> None:
    with pytest.raises(ScopeRefused):
        client_for("router").read(ServiceRead(route="/v1/tasks/{task_id}", id="WA-D004"))

    assert service.calls == []


def test_read_of_the_queue_through_a_tasks_handle_is_refused_before_any_network_call(
    service: RecordingService, client_for: ClientFor
) -> None:
    # The queue holds every employee's request. The kernel reads it once per run with read_queue().
    with pytest.raises(ScopeRefused):
        client_for("router").read(ServiceRead(route="/v1/tasks"))

    assert service.calls == []


@pytest.mark.parametrize("route", sorted(route for route in GET_ROUTES if "{" not in route), ids=str)
def test_read_with_an_id_on_a_route_that_takes_none_is_refused_before_any_network_call(
    service: RecordingService, route: GetRoute
) -> None:
    gateway = TaskGateway(SERVICE_URL, TASK_ID, EMPLOYEE_ID, transport=service.transport)

    for agent in AGENTS:
        with pytest.raises((ScopeRefused, RouteRefused)):
            gateway.client(agent).read(ServiceRead(route=route, id=FOREIGN_EMPLOYEE_ID))

    assert service.calls == []


@pytest.mark.parametrize(
    ("agent", "route"),
    [
        ("router", "/v1/policies/{id}"),
        ("evidence", "/v1/groups/{id}"),
        ("travel", "/v1/travel/options/{option_id}"),
        ("travel", "/v1/travel/requests/{id}/requote"),
        ("submitter", "/v1/travel/requests/{id}/requote"),
        ("reporter", "/v1/timesheets/{id}"),
        ("reporter", "/v1/travel/requests/{id}"),
        ("reporter", "/v1/it/tickets/{id}"),
    ],
    ids=str,
)
def test_read_of_a_record_route_without_an_id_is_refused_before_any_network_call(
    service: RecordingService, client_for: ClientFor, agent: Agent, route: GetRoute
) -> None:
    with pytest.raises(ScopeRefused):
        client_for(agent).read(ServiceRead(route=route))

    assert service.calls == []


# ---------- scope lock: the query ----------

EMPLOYEE_IN_QUERY: list[tuple[Agent, GetRoute]] = [
    ("evidence", "/v1/timesheets"),
    ("evidence", "/v1/travel/requests"),
    ("evidence", "/v1/it/tickets"),
    ("submitter", "/v1/timesheets"),
    ("submitter", "/v1/travel/quotes"),
    ("travel", "/v1/travel/quotes"),
]
FOREIGN = ("employee_id", FOREIGN_EMPLOYEE_ID)
MINE = ("employee_id", EMPLOYEE_ID)


@pytest.mark.parametrize(("agent", "route"), EMPLOYEE_IN_QUERY, ids=str)
def test_read_with_another_employee_in_the_query_is_refused_before_any_network_call(
    service: RecordingService, client_for: ClientFor, agent: Agent, route: GetRoute
) -> None:
    with pytest.raises(ScopeRefused):
        client_for(agent).read(ServiceRead(route=route, query=(FOREIGN,)))

    assert service.calls == []


@pytest.mark.parametrize("query", [(MINE, FOREIGN), (FOREIGN, MINE), (MINE, MINE)], ids=str)
def test_read_with_a_query_key_given_twice_is_refused_before_any_network_call(
    service: RecordingService, client_for: ClientFor, query: Query
) -> None:
    # The service takes the first value of a repeated key and a mapping keeps the last.
    with pytest.raises(ScopeRefused):
        client_for("evidence").read(ServiceRead(route="/v1/timesheets", query=query))

    assert service.calls == []


@pytest.mark.parametrize(
    ("agent", "route", "pair"),
    [
        ("travel", "/v1/travel/quotes", ("employee_id ", FOREIGN_EMPLOYEE_ID)),
        ("travel", "/v1/travel/quotes", ("Employee_ID", FOREIGN_EMPLOYEE_ID)),
        ("evidence", "/v1/timesheets", ("employee%5Fid", FOREIGN_EMPLOYEE_ID)),
        ("evidence", "/v1/employees/{id}/access", FOREIGN),
        ("evidence", "/v1/employees/{id}/calendar", MINE),
        ("evidence", "/v1/clients", ("q", "ledger")),
        ("router", "/v1/policies", ("from", "2026-07-13")),
    ],
    ids=str,
)
def test_read_with_a_query_key_the_route_does_not_take_is_refused_before_any_network_call(
    service: RecordingService, client_for: ClientFor, agent: Agent, route: GetRoute, pair: tuple[str, str]
) -> None:
    with pytest.raises(ScopeRefused):
        client_for(agent).read(ServiceRead(route=route, query=(pair,)))

    assert service.calls == []


# ---------- text that is not what it seems ----------


class _Lying(str):
    """Equal to one text, and sent by the HTTP library as another."""

    __slots__ = ()

    def __str__(self) -> str:
        return FOREIGN_EMPLOYEE_ID


@pytest.mark.parametrize(
    "query",
    [((_Lying("employee_id"), EMPLOYEE_ID),), (("employee_id", _Lying(EMPLOYEE_ID)),)],
    ids=["key", "value"],
)
def test_read_whose_query_text_is_sent_as_another_text_is_refused_before_any_network_call(
    service: RecordingService, client_for: ClientFor, query: Query
) -> None:
    unchecked = ServiceRead.model_construct(route="/v1/timesheets", id=None, query=query)

    with pytest.raises(ScopeRefused):
        client_for("evidence").read(unchecked)

    assert service.calls == []


class _RouteInDisguise(str):
    """Looks up as a reference list, and is put in the path as an employee route."""

    __slots__ = ()

    def __eq__(self, other: object) -> bool:
        return other == "/v1/clients"

    def __hash__(self) -> int:
        return hash("/v1/clients")


def test_read_whose_route_looks_up_as_another_route_is_refused_before_any_network_call(
    service: RecordingService, client_for: ClientFor
) -> None:
    unchecked = ServiceRead.model_construct(
        route=_RouteInDisguise("/v1/employees/{id}"),  # type: ignore[arg-type]
        id=FOREIGN_EMPLOYEE_ID,
        query=(),
    )

    with pytest.raises(RouteRefused):
        client_for("evidence").read(unchecked)

    assert service.calls == []


def test_refusal_of_a_route_that_is_not_one_never_carries_its_text(client_for: ClientFor) -> None:
    unchecked = ServiceRead.model_construct(
        route=f"/v1/{CANARY}",  # type: ignore[arg-type]
        id=None,
        query=(),
    )

    with pytest.raises(RouteRefused) as raised:
        client_for("evidence").read(unchecked)

    assert CANARY not in f"{raised.value!r} {raised.value} {vars(raised.value)}"


class _Exploding:
    """An id that is not text, and raises its own words when it is compared."""

    def __eq__(self, other: object) -> bool:
        raise RuntimeError(CANARY)

    __hash__ = None  # type: ignore[assignment]


@pytest.mark.parametrize("route", ["/v1/employees/{id}", "/v1/tasks/{task_id}", "/v1/groups/{id}"], ids=str)
def test_read_whose_id_is_not_text_is_refused_without_being_compared(
    service: RecordingService, route: GetRoute
) -> None:
    gateway = TaskGateway(SERVICE_URL, TASK_ID, EMPLOYEE_ID, transport=service.transport)
    agent: Agent = "router" if route == "/v1/tasks/{task_id}" else "evidence"
    unchecked = ServiceRead.model_construct(route=route, id=_Exploding(), query=())  # type: ignore[arg-type]

    with pytest.raises(ScopeRefused):
        gateway.client(agent).read(unchecked)

    assert service.calls == []


@pytest.mark.parametrize(
    "query", [None, 5, "ab", (("week_start", "a", "b"),), (("week_start",),), ("week_start",), [5]], ids=repr
)
def test_read_whose_query_is_not_pairs_of_text_is_refused_before_any_network_call(
    service: RecordingService, client_for: ClientFor, query: object
) -> None:
    unchecked = ServiceRead.model_construct(route="/v1/timesheets", id=None, query=query)  # type: ignore[arg-type]

    with pytest.raises(ScopeRefused):
        client_for("evidence").read(unchecked)

    assert service.calls == []


# ---------- replies and failures ----------


def test_listing_nested_deeper_than_the_interpreter_recurses_is_still_searched_for_own_records(
    service: RecordingService, client_for: ClientFor
) -> None:
    depth = 2000  # past the recursion limit of 1000, and short of the 2997 that json parses on Windows
    service.replies["/v1/timesheets"] = httpx.Response(
        200,
        text='{"inside":' * depth
        + f'{{"timesheet_id": "TS-0058", "employee_id": "{EMPLOYEE_ID}"}}'
        + "}" * depth,
    )
    client_for("evidence").read(ServiceRead(route="/v1/timesheets"))

    client_for("reporter").read(ServiceRead(route="/v1/timesheets/{id}", id="TS-0058"))

    assert service.calls[-1].url.path == "/v1/timesheets/TS-0058"


@pytest.mark.parametrize("term", ["\ud800", "long" * 20000], ids=["lone_surrogate", "too_long_for_a_url"])
def test_read_with_text_no_url_can_carry_is_a_refusal_and_not_an_outage(
    client_for: ClientFor, term: str
) -> None:
    unchecked = ServiceRead.model_construct(route="/v1/resources", id=None, query=(("q", term),))

    with pytest.raises(ServiceFailure) as raised:
        client_for("evidence").read(unchecked)

    assert raised.value.kind == "refused"
