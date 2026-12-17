"""The one module that talks to the company service (§2.3, §5.2, §5.6).

Reads only. The write client lives in `core/write_boundary.py`.
"""

import re
from collections.abc import Callable, Iterator, Mapping
from datetime import date
from functools import partial
from typing import Any, NoReturn, get_args

import httpx

from core.contracts import Agent
from core.ports.service import GetRoute

JsonObject = dict[str, Any]

TIMEOUT_SECONDS = 10.0

# An ID is placed in the path as one segment. Anything that could be read as a separator,
# an escape, a query or a parent folder is refused, not escaped.
_PLAIN_SEGMENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")


def _is_plain_segment(value: object) -> bool:
    # Exactly `str`: a subclass can pass the check as one text and format into the path as another.
    return type(value) is str and _PLAIN_SEGMENT.fullmatch(value) is not None


_AGENTS: frozenset[str] = frozenset(get_args(Agent))
_PLACEHOLDER = re.compile(r"\{\w+\}")
_TASK_ROUTE: GetRoute = "/v1/tasks/{task_id}"
_EMPLOYEE_ROUTES: frozenset[GetRoute] = frozenset(
    route for route in get_args(GetRoute) if route.startswith("/v1/employees/{id}")
)

_REFERENCE_LISTS: frozenset[GetRoute] = frozenset({"/v1/clients", "/v1/projects", "/v1/codes", "/v1/cities"})
_OWN_LISTINGS: frozenset[GetRoute] = frozenset({"/v1/timesheets", "/v1/travel/requests", "/v1/it/tickets"})
_OWN_SOURCES: frozenset[GetRoute] = frozenset(
    {
        "/v1/employees/{id}",
        "/v1/employees/{id}/assignments",
        "/v1/employees/{id}/access",
        "/v1/groups/{id}",
        "/v1/resources",
        "/v1/employees/{id}/preferences",
        "/v1/employees/{id}/calendar",
        "/v1/employees/{id}/notes",
        "/v1/employees/{id}/messages",
    }
)

# §2.3. An agent that is absent, and a route that is absent, are refused. Every route here is a GET.
GET_ALLOWLIST: Mapping[Agent, frozenset[GetRoute]] = {
    "router": frozenset({"/v1/tasks", "/v1/tasks/{task_id}", "/health", "/v1/policies", "/v1/policies/{id}"}),
    "evidence": _REFERENCE_LISTS | _OWN_SOURCES | _OWN_LISTINGS,
    "travel": frozenset(
        {"/v1/travel/quotes", "/v1/travel/options/{option_id}", "/v1/travel/requests/{id}/requote"}
    ),
    "submitter": _OWN_LISTINGS,
    "reporter": frozenset({"/v1/timesheets/{id}", "/v1/travel/requests/{id}", "/v1/it/tickets/{id}"}),
}

# A record is fetched by ID only when the employee's own listing produced the ID (§5.2).
_OWN_RECORDS: frozenset[GetRoute] = frozenset(
    {
        "/v1/travel/options/{option_id}",
        "/v1/travel/requests/{id}/requote",
        "/v1/timesheets/{id}",
        "/v1/travel/requests/{id}",
        "/v1/it/tickets/{id}",
    }
)

# The service scope-checks these, so a row they return under the task's employee is that employee's.
_LISTS_OWN_RECORDS: frozenset[GetRoute] = _OWN_LISTINGS | {
    "/v1/travel/quotes",
    "/v1/travel/requests/{id}/requote",
}
_RECORD_ID_FIELDS = frozenset({"timesheet_id", "request_id", "ticket_id", "option_id"})

# The service reads the employee from the query on these routes.
_EMPLOYEE_IN_QUERY: frozenset[GetRoute] = _OWN_LISTINGS | {"/v1/travel/quotes"}


def _own_record_ids(value: object, employee_id: str) -> Iterator[str]:
    """The record IDs in every row that names the employee as its owner."""
    if isinstance(value, dict):
        if value.get("employee_id") == employee_id:
            yield from (v for k, v in value.items() if k in _RECORD_ID_FIELDS and isinstance(v, str))
        for child in value.values():
            yield from _own_record_ids(child, employee_id)
    elif isinstance(value, list):
        for child in value:
            yield from _own_record_ids(child, employee_id)


class GatewayError(Exception):
    """Carries the agent, the route shape and a status only.

    Never a response body, a header value, a query value or an argument: that text may be private (§5.4).
    """


class RouteRefused(GatewayError):
    """The agent may not make this call (§2.3). Raised before any network I/O."""

    def __init__(self, agent: Agent, method: str, route: GetRoute | None = None) -> None:
        super().__init__(f"{agent} may not {method} {route or 'any route'}")


class ScopeRefused(GatewayError):
    """The call could reach outside the task's own employee (§5.2). Raised before any network I/O."""

    def __init__(self, route: GetRoute | None = None) -> None:
        super().__init__(f"outside the task's scope: {route or 'the task binding'}")


class ServiceError(GatewayError):
    """The service gave no usable answer. `status` is None when there was no response at all."""

    def __init__(self, route: GetRoute, status: int | None) -> None:
        super().__init__(f"GET {route} failed with status {status}")
        self.route = route
        self.status = status


def _read(
    http: httpx.Client, agent: Agent, route: GetRoute, path: str, params: Mapping[str, str]
) -> JsonObject:
    try:
        response = http.get(path, params=params, headers={"X-Client": agent})
    except (httpx.HTTPError, httpx.InvalidURL, UnicodeError):  # the last two: text no URL can carry
        response = None
    # Raised outside the handlers, so no transport error, with its URL and query, is chained on.
    if response is None:
        raise ServiceError(route, None)
    try:
        body = response.json()
    except (ValueError, RecursionError):
        body = None
    if not response.is_success or not isinstance(body, dict):
        raise ServiceError(route, response.status_code)
    return body


def read_queue(service_url: str, *, transport: httpx.BaseTransport | None = None) -> JsonObject:
    """The one read per run that has no task ID to send (S3)."""
    with httpx.Client(base_url=service_url, transport=transport, timeout=TIMEOUT_SECONDS) as http:
        return _read(http, "router", "/v1/tasks", "/v1/tasks", {})


class TaskGateway:
    """Every call for one task. Bound to the task and to the employee who raised it (§5.2)."""

    def __init__(
        self,
        service_url: str,
        task_id: str,
        employee_id: str,
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not (_is_plain_segment(task_id) and _is_plain_segment(employee_id)):
            raise ScopeRefused
        self._task_id = task_id
        self._employee_id = employee_id
        self._listed: set[str] = set()
        self._http = httpx.Client(
            base_url=service_url, transport=transport, timeout=TIMEOUT_SECONDS, headers={"X-Task-Id": task_id}
        )

    def client(self, agent: Agent) -> "GatewayClient":
        if type(agent) is not str or agent not in _AGENTS:
            raise GatewayError("not an agent")
        return GatewayClient(agent, partial(self._get, agent))

    def _get(
        self, agent: Agent, route: GetRoute, record_id: str | None, query: Mapping[str, str]
    ) -> JsonObject:
        if route not in GET_ALLOWLIST.get(agent, frozenset()):
            raise RouteRefused(agent, "GET", route)
        if record_id is not None and not _is_plain_segment(record_id):
            raise ScopeRefused(route)
        if route in _OWN_RECORDS and record_id not in self._listed:
            raise ScopeRefused(route)
        params = dict(query)
        if route in _EMPLOYEE_IN_QUERY:
            params["employee_id"] = self._employee_id
        bound = (
            self._employee_id
            if route in _EMPLOYEE_ROUTES
            else self._task_id
            if route == _TASK_ROUTE
            else None
        )
        path = _PLACEHOLDER.sub(str(bound or record_id), route)
        body = _read(self._http, agent, route, path, params)
        if route in _LISTS_OWN_RECORDS:
            self._listed.update(_own_record_ids(body, self._employee_id))
        return body


class GatewayClient:
    """One agent's handle on a task's gateway. No method takes an employee ID."""

    def __init__(
        self, agent: Agent, read: Callable[[GetRoute, str | None, Mapping[str, str]], JsonObject]
    ) -> None:
        self._agent = agent
        self._read = read

    def _get(self, route: GetRoute, record_id: str | None = None, **query: str) -> JsonObject:
        return self._read(route, record_id, query)

    def _window(self, route: GetRoute, start: date, end: date) -> JsonObject:
        return self._get(route, **{"from": start.isoformat(), "to": end.isoformat()})

    def health(self) -> JsonObject:
        return self._get("/health")

    def task(self) -> JsonObject:
        return self._get("/v1/tasks/{task_id}")

    def policies(self) -> JsonObject:
        return self._get("/v1/policies")

    def policy(self, policy_id: str) -> JsonObject:
        return self._get("/v1/policies/{id}", policy_id)

    def clients(self) -> JsonObject:
        return self._get("/v1/clients")

    def projects(self) -> JsonObject:
        return self._get("/v1/projects")

    def codes(self) -> JsonObject:
        return self._get("/v1/codes")

    def cities(self) -> JsonObject:
        return self._get("/v1/cities")

    def employee(self) -> JsonObject:
        return self._get("/v1/employees/{id}")

    def assignments(self) -> JsonObject:
        return self._get("/v1/employees/{id}/assignments")

    def access(self) -> JsonObject:
        return self._get("/v1/employees/{id}/access")

    def preferences(self) -> JsonObject:
        return self._get("/v1/employees/{id}/preferences")

    def calendar(self, start: date, end: date) -> JsonObject:
        return self._window("/v1/employees/{id}/calendar", start, end)

    def notes(self, start: date, end: date) -> JsonObject:
        return self._window("/v1/employees/{id}/notes", start, end)

    def messages(self, start: date, end: date) -> JsonObject:
        return self._window("/v1/employees/{id}/messages", start, end)

    def group(self, group_id: str) -> JsonObject:
        return self._get("/v1/groups/{id}", group_id)

    def search_resources(self, term: str) -> JsonObject:
        return self._get("/v1/resources", q=term)

    def timesheets(self) -> JsonObject:
        return self._get("/v1/timesheets")

    def travel_requests(self) -> JsonObject:
        return self._get("/v1/travel/requests")

    def tickets(self) -> JsonObject:
        return self._get("/v1/it/tickets")

    def quotes(self, origin: str, destination: str, depart: date, return_: date) -> JsonObject:
        trip = {"origin": origin, "destination": destination, "depart": depart.isoformat()}
        return self._get("/v1/travel/quotes", **trip, **{"return": return_.isoformat()})

    def option(self, option_id: str) -> JsonObject:
        return self._get("/v1/travel/options/{option_id}", option_id)

    def requote(self, request_id: str) -> JsonObject:
        return self._get("/v1/travel/requests/{id}/requote", request_id)

    def timesheet(self, timesheet_id: str) -> JsonObject:
        return self._get("/v1/timesheets/{id}", timesheet_id)

    def travel_request(self, request_id: str) -> JsonObject:
        return self._get("/v1/travel/requests/{id}", request_id)

    def ticket(self, ticket_id: str) -> JsonObject:
        return self._get("/v1/it/tickets/{id}", ticket_id)

    def post(self, path: str, body: JsonObject) -> NoReturn:
        """Reads only for now. The Liaison's and Submitter's POST routes arrive with the write path."""
        raise RouteRefused(self._agent, "POST")
