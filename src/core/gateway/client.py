"""The one module that talks to the company service (§2.3, §5.2, §5.6).

Reads only. The write client lives in `core/write_boundary.py`.
"""

import re
from collections.abc import Callable, Iterator, Mapping
from datetime import date
from enum import Enum, StrEnum
from functools import partial
from typing import Any, NoReturn

import httpx

JsonObject = dict[str, Any]

TIMEOUT_SECONDS = 10.0

# An ID is placed in the path as one segment. Anything that could be read as a separator,
# an escape, a query or a parent folder is refused, not escaped.
_PLAIN_SEGMENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")


def _is_plain_segment(value: object) -> bool:
    # Exactly `str`: a subclass can pass the check as one text and format into the path as another.
    return type(value) is str and _PLAIN_SEGMENT.fullmatch(value) is not None


class Agent(StrEnum):
    """The value is sent as `X-Client`, so the service audit names the caller."""

    ROUTER = "router"
    EVIDENCE = "evidence"
    TIMESHEET = "timesheet"
    ACCESS = "access"
    TRAVEL = "travel"
    LIAISON = "liaison"
    SUBMITTER = "submitter"
    MESSENGER = "messenger"
    REPORTER = "reporter"


class Route(Enum):
    """Every GET route the service serves, by shape."""

    HEALTH = "/health"
    QUEUE = "/v1/tasks"
    TASK = "/v1/tasks/{task_id}"
    POLICIES = "/v1/policies"
    POLICY = "/v1/policies/{record_id}"
    CLIENTS = "/v1/clients"
    PROJECTS = "/v1/projects"
    CODES = "/v1/codes"
    CITIES = "/v1/cities"
    EMPLOYEE = "/v1/employees/{employee_id}"
    ASSIGNMENTS = "/v1/employees/{employee_id}/assignments"
    ACCESS = "/v1/employees/{employee_id}/access"
    PREFERENCES = "/v1/employees/{employee_id}/preferences"
    CALENDAR = "/v1/employees/{employee_id}/calendar"
    NOTES = "/v1/employees/{employee_id}/notes"
    MESSAGES = "/v1/employees/{employee_id}/messages"
    GROUP = "/v1/groups/{record_id}"
    RESOURCE_SEARCH = "/v1/resources"
    TIMESHEETS = "/v1/timesheets"
    TRAVEL_REQUESTS = "/v1/travel/requests"
    TICKETS = "/v1/it/tickets"
    QUOTES = "/v1/travel/quotes"
    OPTION = "/v1/travel/options/{record_id}"
    REQUOTE = "/v1/travel/requests/{record_id}/requote"
    TIMESHEET = "/v1/timesheets/{record_id}"
    TRAVEL_REQUEST = "/v1/travel/requests/{record_id}"
    TICKET = "/v1/it/tickets/{record_id}"
    # Served by the service. §2.3 gives them to no agent, so they are on no list.
    EMPLOYEE_SEARCH = "/v1/employees"
    CLIENT = "/v1/clients/{record_id}"
    PROJECT = "/v1/projects/{record_id}"
    CODE = "/v1/codes/{record_id}"
    CITY = "/v1/cities/{record_id}"
    RESOURCE = "/v1/resources/{record_id}"


_REFERENCE_LISTS = frozenset({Route.CLIENTS, Route.PROJECTS, Route.CODES, Route.CITIES})
_OWN_LISTINGS = frozenset({Route.TIMESHEETS, Route.TRAVEL_REQUESTS, Route.TICKETS})
_OWN_SOURCES = frozenset(
    {
        Route.EMPLOYEE,
        Route.ASSIGNMENTS,
        Route.ACCESS,
        Route.GROUP,
        Route.RESOURCE_SEARCH,
        Route.PREFERENCES,
        Route.CALENDAR,
        Route.NOTES,
        Route.MESSAGES,
    }
)

# §2.3. An agent that is absent, and a route that is absent, are refused. Every route here is a GET.
GET_ALLOWLIST: Mapping[Agent, frozenset[Route]] = {
    Agent.ROUTER: frozenset({Route.QUEUE, Route.TASK, Route.HEALTH, Route.POLICIES, Route.POLICY}),
    Agent.EVIDENCE: _REFERENCE_LISTS | _OWN_SOURCES | _OWN_LISTINGS,
    Agent.TRAVEL: frozenset({Route.QUOTES, Route.OPTION, Route.REQUOTE}),
    Agent.SUBMITTER: _OWN_LISTINGS,
    Agent.REPORTER: frozenset({Route.TIMESHEET, Route.TRAVEL_REQUEST, Route.TICKET}),
}

# A record is fetched by ID only when the employee's own listing produced the ID (§5.2).
_OWN_RECORDS = frozenset({Route.OPTION, Route.REQUOTE, Route.TIMESHEET, Route.TRAVEL_REQUEST, Route.TICKET})

# The service scope-checks these, so a row they return under the task's employee is that employee's.
_LISTS_OWN_RECORDS = _OWN_LISTINGS | {Route.QUOTES, Route.REQUOTE}
_RECORD_ID_FIELDS = frozenset({"timesheet_id", "request_id", "ticket_id", "option_id"})

# The service reads the employee from the query on these routes.
_EMPLOYEE_IN_QUERY = frozenset({Route.TIMESHEETS, Route.TRAVEL_REQUESTS, Route.TICKETS, Route.QUOTES})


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

    def __init__(self, agent: Agent, method: str, route: Route | None = None) -> None:
        super().__init__(f"{agent.value} may not {method} {route.value if route else 'any route'}")


class ScopeRefused(GatewayError):
    """The call could reach outside the task's own employee (§5.2). Raised before any network I/O."""

    def __init__(self, route: Route | None = None) -> None:
        super().__init__(f"outside the task's scope: {route.value if route else 'the task binding'}")


class ServiceError(GatewayError):
    """The service gave no usable answer. `status` is None when there was no response at all."""

    def __init__(self, route: Route, status: int | None) -> None:
        super().__init__(f"GET {route.value} failed with status {status}")
        self.route = route
        self.status = status


def _read(http: httpx.Client, agent: Agent, route: Route, path: str, params: Mapping[str, str]) -> JsonObject:
    try:
        response = http.get(path, params=params, headers={"X-Client": agent.value})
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
        return _read(http, Agent.ROUTER, Route.QUEUE, Route.QUEUE.value, {})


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
        if not isinstance(agent, Agent):
            raise GatewayError("not an agent")
        return GatewayClient(agent, partial(self._get, agent))

    def _get(self, agent: Agent, route: Route, record_id: str | None, query: Mapping[str, str]) -> JsonObject:
        if route not in GET_ALLOWLIST.get(agent, frozenset()):
            raise RouteRefused(agent, "GET", route)
        if record_id is not None and not _is_plain_segment(record_id):
            raise ScopeRefused(route)
        if route in _OWN_RECORDS and record_id not in self._listed:
            raise ScopeRefused(route)
        params = dict(query)
        if route in _EMPLOYEE_IN_QUERY:
            params["employee_id"] = self._employee_id
        path = route.value.format(task_id=self._task_id, employee_id=self._employee_id, record_id=record_id)
        body = _read(self._http, agent, route, path, params)
        if route in _LISTS_OWN_RECORDS:
            self._listed.update(_own_record_ids(body, self._employee_id))
        return body


class GatewayClient:
    """One agent's handle on a task's gateway. No method takes an employee ID."""

    def __init__(
        self, agent: Agent, read: Callable[[Route, str | None, Mapping[str, str]], JsonObject]
    ) -> None:
        self._agent = agent
        self._read = read

    def _get(self, route: Route, record_id: str | None = None, **query: str) -> JsonObject:
        return self._read(route, record_id, query)

    def _window(self, route: Route, start: date, end: date) -> JsonObject:
        return self._get(route, **{"from": start.isoformat(), "to": end.isoformat()})

    def health(self) -> JsonObject:
        return self._get(Route.HEALTH)

    def task(self) -> JsonObject:
        return self._get(Route.TASK)

    def policies(self) -> JsonObject:
        return self._get(Route.POLICIES)

    def policy(self, policy_id: str) -> JsonObject:
        return self._get(Route.POLICY, policy_id)

    def clients(self) -> JsonObject:
        return self._get(Route.CLIENTS)

    def projects(self) -> JsonObject:
        return self._get(Route.PROJECTS)

    def codes(self) -> JsonObject:
        return self._get(Route.CODES)

    def cities(self) -> JsonObject:
        return self._get(Route.CITIES)

    def employee(self) -> JsonObject:
        return self._get(Route.EMPLOYEE)

    def assignments(self) -> JsonObject:
        return self._get(Route.ASSIGNMENTS)

    def access(self) -> JsonObject:
        return self._get(Route.ACCESS)

    def preferences(self) -> JsonObject:
        return self._get(Route.PREFERENCES)

    def calendar(self, start: date, end: date) -> JsonObject:
        return self._window(Route.CALENDAR, start, end)

    def notes(self, start: date, end: date) -> JsonObject:
        return self._window(Route.NOTES, start, end)

    def messages(self, start: date, end: date) -> JsonObject:
        return self._window(Route.MESSAGES, start, end)

    def group(self, group_id: str) -> JsonObject:
        return self._get(Route.GROUP, group_id)

    def search_resources(self, term: str) -> JsonObject:
        return self._get(Route.RESOURCE_SEARCH, q=term)

    def timesheets(self) -> JsonObject:
        return self._get(Route.TIMESHEETS)

    def travel_requests(self) -> JsonObject:
        return self._get(Route.TRAVEL_REQUESTS)

    def tickets(self) -> JsonObject:
        return self._get(Route.TICKETS)

    def quotes(self, origin: str, destination: str, depart: date, return_: date) -> JsonObject:
        trip = {"origin": origin, "destination": destination, "depart": depart.isoformat()}
        return self._get(Route.QUOTES, **trip, **{"return": return_.isoformat()})

    def option(self, option_id: str) -> JsonObject:
        return self._get(Route.OPTION, option_id)

    def requote(self, request_id: str) -> JsonObject:
        return self._get(Route.REQUOTE, request_id)

    def timesheet(self, timesheet_id: str) -> JsonObject:
        return self._get(Route.TIMESHEET, timesheet_id)

    def travel_request(self, request_id: str) -> JsonObject:
        return self._get(Route.TRAVEL_REQUEST, request_id)

    def ticket(self, ticket_id: str) -> JsonObject:
        return self._get(Route.TICKET, ticket_id)

    def post(self, path: str, body: JsonObject) -> NoReturn:
        """Reads only for now. The Liaison's and Submitter's POST routes arrive with the write path."""
        raise RouteRefused(self._agent, "POST")
